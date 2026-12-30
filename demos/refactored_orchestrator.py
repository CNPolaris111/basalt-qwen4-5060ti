"""Distributed rate-limited task orchestrator for local inference pipelines."""

from __future__ import annotations

import asyncio
import dataclasses
import enum
import hashlib
import heapq
import logging
import time
from collections import deque
from typing import Any, Awaitable, Callable, Deque, Dict, List, Optional, Tuple

logger = logging.getLogger("pipeline.orchestrator")

DEFAULT_MAX_RETRIES = 5
DEFAULT_QUEUE_CAPACITY = 2048
DEFAULT_HEARTBEAT_INTERVAL = 5.0
DEFAULT_CIRCUIT_THRESHOLD = 8
DEFAULT_CIRCUIT_COOLDOWN = 30.0


class TaskState(enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


@dataclasses.dataclass(order=True)
class ScheduledItem:
    priority: int
    sequence: int
    task_id: str = dataclasses.field(compare=False)
    payload: Dict[str, Any] = dataclasses.field(compare=False)
    enqueued_at: float = dataclasses.field(default_factory=time.monotonic, compare=False)
    timeout_s: float = dataclasses.field(default=60.0, compare=False)
    attempts: int = dataclasses.field(default=0, compare=False)


@dataclasses.dataclass
class RetryPolicy:
    max_retries: int = DEFAULT_MAX_RETRIES
    backoff_base: float = 0.5
    backoff_cap: float = 15.0
    jitter_ratio: float = 0.10

    def compute_delay(self, attempt: int, task_id: str) -> float:
        raw = min(self.backoff_cap, self.backoff_base * (2 ** max(0, attempt - 1)))
        digest = hashlib.sha256(f"{task_id}:{attempt}".encode("utf-8")).digest()
        unit = int.from_bytes(digest[:4], "big") / float(2**32)
        jitter = (unit * 2.0 - 1.0) * self.jitter_ratio * raw
        return max(0.01, raw + jitter)


@dataclasses.dataclass
class TaskResult:
    task_id: str
    state: TaskState
    value: Any = None
    error: Optional[str] = None
    attempts: int = 0
    queue_wait_ms: float = 0.0
    exec_ms: float = 0.0


class TokenBucketLimiter:
    """Async token bucket rate limiter with burst control."""

    def __init__(self, rate_per_sec: float, capacity: float) -> None:
        if rate_per_sec <= 0 or capacity <= 0:
            raise ValueError("rate_per_sec and capacity must be positive")
        self._rate = float(rate_per_sec)
        self._capacity = float(capacity)
        self._tokens = float(capacity)
        self._updated = time.monotonic()
        self._lock = asyncio.Lock()

    def _refill(self, now: float) -> None:
        elapsed = max(0.0, now - self._updated)
        self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
        self._updated = now

    async def acquire(self, cost: float = 1.0) -> float:
        waited = 0.0
        while True:
            async with self._lock:
                now = time.monotonic()
                self._refill(now)
                if self._tokens >= cost:
                    self._tokens -= cost
                    return waited
                deficit = cost - self._tokens
                sleep_s = deficit / self._rate
            t0 = time.monotonic()
            await asyncio.sleep(sleep_s)
            waited += time.monotonic() - t0


class CircuitBreaker:
    """Sliding-window failure circuit breaker protecting downstream workers."""

    def __init__(
        self,
        failure_threshold: int = DEFAULT_CIRCUIT_THRESHOLD,
        cooldown_s: float = DEFAULT_CIRCUIT_COOLDOWN,
    ) -> None:
        self._threshold = failure_threshold
        self._cooldown_s = cooldown_s
        self._consecutive_failures = 0
        self._opened_until = 0.0

    def allow_request(self) -> bool:
        now = time.monotonic()
        if now < self._opened_until:
            return False
        return True

    def record_success(self) -> None:
        self._consecutive_failures = 0
        self._opened_until = 0.0

    def record_failure(self) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures >= self._threshold:
            self._opened_until = time.monotonic() + self._cooldown_s
            logger.warning(
                "Circuit breaker opened for %.1fs after %d failures",
                self._cooldown_s,
                self._consecutive_failures,
            )

    @property
    def is_open(self) -> bool:
        return time.monotonic() < self._opened_until


class MetricsCollector:
    """Tracks rolling latency percentiles and throughput counters."""

    def __init__(self, window_size: int = 512) -> None:
        self._window_size = window_size
        self._latencies_ms: Deque[float] = deque(maxlen=window_size)
        self._queue_waits_ms: Deque[float] = deque(maxlen=window_size)
        self._counts: Dict[str, int] = {state.value: 0 for state in TaskState}
        self._total_submitted = 0
        self._total_retried = 0

    def record_submit(self) -> None:
        self._total_submitted += 1

    def record_retry(self) -> None:
        self._total_retried += 1

    def record_completion(self, result: TaskResult) -> None:
        self._counts[result.state.value] = self._counts.get(result.state.value, 0) + 1
        self._latencies_ms.append(result.exec_ms)
        self._queue_waits_ms.append(result.queue_wait_ms)

    @staticmethod
    def _percentile(samples: List[float], pct: float) -> float:
        if not samples:
            return 0.0
        ordered = sorted(samples)
        idx = int(round((pct / 100.0) * (len(ordered) - 1)))
        return ordered[max(0, min(len(ordered) - 1, idx))]

    def get_stats(self) -> Dict[str, Any]:
        lat = list(self._latencies_ms)
        wait = list(self._queue_waits_ms)
        return {
            "version": "2.1.0",
            "submitted": self._total_submitted,
            "retried": self._total_retried,
            "states": dict(self._counts),
            "exec_p50_ms": round(self._percentile(lat, 50.0), 2),
            "exec_p95_ms": round(self._percentile(lat, 95.0), 2),
            "exec_p99_ms": round(self._percentile(lat, 99.0), 2),
            "queue_p50_ms": round(self._percentile(wait, 50.0), 2),
            "queue_p95_ms": round(self._percentile(wait, 95.0), 2),
        }


class PriorityWorkerPool:
    """Bounded async priority queue with worker pool, retries, and circuit breaker."""

    def __init__(
        self,
        handler: Callable[[Dict[str, Any]], Awaitable[Any]],
        concurrency: int = 8,
        capacity: int = DEFAULT_QUEUE_CAPACITY,
        retry_policy: Optional[RetryPolicy] = None,
        limiter: Optional[TokenBucketLimiter] = None,
        breaker: Optional[CircuitBreaker] = None,
    ) -> None:
        self._handler = handler
        self._concurrency = max(1, concurrency)
        self._capacity = max(1, capacity)
        self._retry = retry_policy or RetryPolicy()
        self._limiter = limiter
        self._breaker = breaker or CircuitBreaker()
        self._metrics = MetricsCollector()

        self._heap: List[ScheduledItem] = []
        self._seq = 0
        self._futures: Dict[str, asyncio.Future[TaskResult]] = {}
        self._condition = asyncio.Condition()
        self._workers: List[asyncio.Task[None]] = []
        self._stopping = False

    async def start(self) -> None:
        if self._workers:
            return
        self._stopping = False
        for worker_idx in range(self._concurrency):
            task = asyncio.create_task(
                self._worker_loop(worker_idx),
                name=f"priority-worker-{worker_idx}",
            )
            self._workers.append(task)

    async def stop(self, drain: bool = True) -> None:
        async with self._condition:
            self._stopping = True
            if not drain:
                while self._heap:
                    item = heapq.heappop(self._heap)
                    fut = self._futures.pop(item.task_id, None)
                    if fut and not fut.done():
                        fut.set_result(
                            TaskResult(
                                task_id=item.task_id,
                                state=TaskState.CANCELLED,
                                attempts=item.attempts,
                            )
                        )
            self._condition.notify_all()
        if self._workers:
            await asyncio.gather(*self._workers, return_exceptions=True)
            self._workers.clear()

    async def submit(
        self,
        task_id: str,
        payload: Dict[str, Any],
        priority: int = 10,
        timeout_s: float = 60.0,
    ) -> asyncio.Future[TaskResult]:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[TaskResult] = loop.create_future()
        async with self._condition:
            if self._stopping:
                raise RuntimeError("Worker pool is shutting down")
            if len(self._heap) >= self._capacity:
                raise asyncio.QueueFull(f"Queue reached capacity {self._capacity}")
            self._seq += 1
            item = ScheduledItem(
                priority=priority,
                sequence=self._seq,
                task_id=task_id,
                payload=payload,
                timeout_s=timeout_s,
            )
            heapq.heappush(self._heap, item)
            self._futures[task_id] = fut
            self._metrics.record_submit()
            self._condition.notify(1)
        return fut

    async def _pop_next(self) -> Optional[ScheduledItem]:
        async with self._condition:
            while not self._heap and not self._stopping:
                await self._condition.wait()
            if not self._heap and self._stopping:
                return None
            return heapq.heappop(self._heap)

    async def _execute_with_retry(self, item: ScheduledItem) -> TaskResult:
        queue_wait_ms = (time.monotonic() - item.enqueued_at) * 1000.0
        start_exec = time.monotonic()
        last_error: Optional[str] = None

        while item.attempts <= self._retry.max_retries:
            if not self._breaker.allow_request():
                return TaskResult(
                    task_id=item.task_id,
                    state=TaskState.FAILED,
                    error="circuit_breaker_open",
                    attempts=item.attempts,
                    queue_wait_ms=queue_wait_ms,
                    exec_ms=(time.monotonic() - start_exec) * 1000.0,
                )

            if self._limiter is not None:
                await self._limiter.acquire(1.0)

            item.attempts += 1
            try:
                value = await asyncio.wait_for(
                    self._handler(item.payload),
                    timeout=item.timeout_s,
                )
                self._breaker.record_success()
                return TaskResult(
                    task_id=item.task_id,
                    state=TaskState.SUCCEEDED,
                    value=value,
                    attempts=item.attempts,
                    queue_wait_ms=queue_wait_ms,
                    exec_ms=(time.monotonic() - start_exec) * 1000.0,
                )
            except asyncio.TimeoutError:
                last_error = f"timeout after {item.timeout_s:.1f}s"
                self._breaker.record_failure()
                if item.attempts > self._retry.max_retries:
                    return TaskResult(
                        task_id=item.task_id,
                        state=TaskState.TIMED_OUT,
                        error=last_error,
                        attempts=item.attempts,
                        queue_wait_ms=queue_wait_ms,
                        exec_ms=(time.monotonic() - start_exec) * 1000.0,
                    )
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                self._breaker.record_failure()
                if item.attempts > self._retry.max_retries:
                    break

            self._metrics.record_retry()
            delay = self._retry.compute_delay(item.attempts, item.task_id)
            await asyncio.sleep(delay)

        return TaskResult(
            task_id=item.task_id,
            state=TaskState.FAILED,
            error=last_error,
            attempts=item.attempts,
            queue_wait_ms=queue_wait_ms,
            exec_ms=(time.monotonic() - start_exec) * 1000.0,
        )

    async def _worker_loop(self, worker_idx: int) -> None:
        logger.debug("Worker %d started", worker_idx)
        while True:
            item = await self._pop_next()
            if item is None:
                return
            result = await self._execute_with_retry(item)
            self._metrics.record_completion(result)
            fut = self._futures.pop(item.task_id, None)
            if fut and not fut.done():
                fut.set_result(result)

    def snapshot_metrics(self) -> Dict[str, Any]:
        stats = self._metrics.get_stats()
        stats["queue_depth"] = len(self._heap)
        stats["circuit_open"] = self._breaker.is_open
        return stats
