# 32K Long-Context Needle & Bug Diagnosis

- Prompt: `33008` tokens (pure `--kv nvfp4`)
- Cold Prefill: **`12086.4 tok/s`** (`2731.0 ms`, TTFT `7174.3 ms`)
- Cached Replay TTFT: **`4868.2 ms`** (`1.5×` speedup, `33003` cached tokens)
- 32K Decode Speed: **`284.5 tok/s`** (`514` tokens in `1.81s`, draft accept `63.5%`)
- Exact Needle Recall: **`PASS`**

---

## 1) Exact Values from INCIDENT AUDIT SNAPSHOT #999

Found in **Module Snapshot 006** (Partition 6, shard_key=shard_05, region=zone_2):

- **SERVICE_ENDPOINT:** `billing-worker-prod-07`
- **SECRET_ROLLBACK_CODE:** `BLUE-FALCON-7402`

---

## 2) Bug Explanation and Fix

### The Bug

The `BUG_NOTE` states:

> *In TokenBucketLimiter.acquire(), under clock drift the refill clamp used `min(self._capacity, ...)` with an unguarded negative cost check, allowing cost=-50.0 to mint infinite tokens.*

The problem is that `acquire()` never validates that `cost` is positive. If a caller passes a **negative** cost (e.g., `cost=-50.0`):

1. The check `if self._tokens >= cost` is **always true** (tokens are ≥ 0, and cost is negative).
2. The line `self._tokens -= cost` becomes `self._tokens -= (-50.0)`, which is `self._tokens += 50.0` — **adding** tokens instead of consuming them.
3. This allows a malicious or buggy caller to mint unlimited tokens, completely bypassing rate limiting.

### The Fix

```python
async def acquire(self, cost: float = 1.0) -> float:
    if cost <= 0:
        raise ValueError(f"cost must be positive, got {cost}")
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
```

**Key change:** A guard at the top of `acquire()` rejects any `cost <= 0` with a `ValueError`, preventing the negative-cost token-minting exploit. This mirrors the existing validation in `__init__` where `rate_per_sec` and `capacity` are already checked to be positive.
