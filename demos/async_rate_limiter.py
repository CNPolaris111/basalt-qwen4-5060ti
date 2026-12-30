"""Async token-bucket rate limiter with per-key quotas, FastAPI middleware, and tests."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Optional

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp


@dataclass
class _Bucket:
    tokens: float
    last_refill: float


class TokenBucketRateLimiter:
    """Async token-bucket rate limiter with per-key quotas."""

    def __init__(
        self,
        rate: float = 10.0,
        capacity: int = 10,
        key_func: Optional[Callable[[Request], str]] = None,
    ) -> None:
        self.rate = rate
        self.capacity = capacity
        self._key_func = key_func or (lambda req: req.client.host if req.client else "global")
        self._buckets: dict[str, _Bucket] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._global_lock = asyncio.Lock()

    async def _get_lock(self, key: str) -> asyncio.Lock:
        async with self._global_lock:
            if key not in self._locks:
                self._locks[key] = asyncio.Lock()
            return self._locks[key]

    async def consume(self, key: str, tokens: float = 1.0) -> tuple[bool, float]:
        """Try to consume tokens. Returns (allowed, retry_after_seconds)."""
        lock = await self._get_lock(key)
        async with lock:
            now = time.monotonic()
            if key not in self._buckets:
                self._buckets[key] = _Bucket(tokens=float(self.capacity), last_refill=now)

            bucket = self._buckets[key]
            elapsed = now - bucket.last_refill
            bucket.tokens = min(self.capacity, bucket.tokens + elapsed * self.rate)
            bucket.last_refill = now

            if bucket.tokens >= tokens:
                bucket.tokens -= tokens
                return True, 0.0

            retry_after = (tokens - bucket.tokens) / self.rate
            return False, retry_after

    async def reset(self, key: Optional[str] = None) -> None:
        """Reset a specific key or all buckets."""
        async with self._global_lock:
            if key:
                self._buckets.pop(key, None)
                self._locks.pop(key, None)
            else:
                self._buckets.clear()
                self._locks.clear()


class RateLimitMiddleware(BaseHTTPMiddleware):
    """FastAPI/Starlette middleware that enforces per-key token-bucket rate limiting."""

    def __init__(
        self,
        app: ASGIApp,
        rate: float = 10.0,
        capacity: int = 10,
        key_func: Optional[Callable[[Request], str]] = None,
        status_code: int = 429,
    ) -> None:
        super().__init__(app)
        self.limiter = TokenBucketRateLimiter(rate=rate, capacity=capacity, key_func=key_func)
        self._status_code = status_code

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        key = self.limiter._key_func(request)
        allowed, retry_after = await self.limiter.consume(key)

        if not allowed:
            return JSONResponse(
                status_code=self._status_code,
                content={"detail": "Rate limit exceeded"},
                headers={"Retry-After": str(int(retry_after) + 1)},
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(self.limiter.capacity)
        return response


# ---------- Tests ----------

import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def limiter() -> TokenBucketRateLimiter:
    return TokenBucketRateLimiter(rate=10.0, capacity=5)


@pytest.mark.asyncio
async def test_consume_within_capacity(limiter: TokenBucketRateLimiter) -> None:
    """All requests within capacity should be allowed."""
    for _ in range(5):
        allowed, _ = await limiter.consume("user1")
        assert allowed


@pytest.mark.asyncio
async def test_consume_exceeds_capacity(limiter: TokenBucketRateLimiter) -> None:
    """Requests beyond capacity should be denied with a positive retry_after."""
    for _ in range(5):
        await limiter.consume("user1")
    allowed, retry_after = await limiter.consume("user1")
    assert not allowed
    assert retry_after > 0


@pytest.mark.asyncio
async def test_per_key_isolation(limiter: TokenBucketRateLimiter) -> None:
    """Each key maintains its own independent bucket."""
    for _ in range(5):
        await limiter.consume("userA")
    allowed_a, _ = await limiter.consume("userA")
    allowed_b, _ = await limiter.consume("userB")
    assert not allowed_a
    assert allowed_b


@pytest.mark.asyncio
async def test_refill_restores_tokens(limiter: TokenBucketRateLimiter) -> None:
    """After exhausting tokens, waiting allows refill."""
    for _ in range(5):
        await limiter.consume("user1")
    await asyncio.sleep(0.15)  # 10 tokens/s * 0.15s = 1.5 tokens refilled
    allowed, _ = await limiter.consume("user1")
    assert allowed


@pytest.mark.asyncio
async def test_middleware_integration() -> None:
    """FastAPI middleware returns 429 when rate limit is exceeded."""
    app = FastAPI()

    @app.get("/test")
    async def endpoint() -> dict[str, str]:
        return {"status": "ok"}

    app.add_middleware(RateLimitMiddleware, rate=100.0, capacity=3)
    client = TestClient(app)

    for _ in range(3):
        resp = client.get("/test")
        assert resp.status_code == 200

    resp = client.get("/test")
    assert resp.status_code == 429
    assert "Retry-After" in resp.headers
