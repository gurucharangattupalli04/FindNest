"""
Thread-safe in-memory sliding-window rate limiter for sensitive endpoints.
Provides token-bucket / sliding-window tracking per user key to mitigate enumeration and scraping attacks.
"""
import time
import threading
from collections import defaultdict, deque
from fastapi import HTTPException, status


class SlidingWindowRateLimiter:
    """
    Sliding window rate limiter that tracks request timestamps within a sliding window.
    Thread-safe via reentrant lock.
    """

    def __init__(self, max_requests: int = 10, window_seconds: float = 60.0, max_tracked_keys: int = 10000):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_tracked_keys = max_tracked_keys
        self._requests = defaultdict(deque)
        self._lock = threading.Lock()
        self._ops_since_prune = 0

    def _prune_expired_locked(self, now: float) -> None:
        """Removes all keys whose timestamps have completely aged out to prevent memory bloat."""
        cutoff = now - self.window_seconds
        expired_keys = []
        for k, q in self._requests.items():
            while q and q[0] <= cutoff:
                q.popleft()
            if not q:
                expired_keys.append(k)
        for k in expired_keys:
            self._requests.pop(k, None)
        self._ops_since_prune = 0

    def check_rate_limit(self, key: str) -> None:
        """
        Records an attempt for `key` and raises HTTP 429 if limit is exceeded.
        Includes bounded memory management and auto-pruning.
        """
        now = time.time()
        with self._lock:
            self._ops_since_prune += 1
            if self._ops_since_prune >= 200 or len(self._requests) >= self.max_tracked_keys:
                self._prune_expired_locked(now)

            q = self._requests[key]
            cutoff = now - self.window_seconds
            # Evict timestamps outside current sliding window
            while q and q[0] <= cutoff:
                q.popleft()

            if len(q) >= self.max_requests:
                # Calculate remaining cooldown window from oldest timestamp
                retry_after = max(1, int(self.window_seconds - (now - q[0])))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Rate limit exceeded: maximum {self.max_requests} requests per {int(self.window_seconds)} seconds. Please try again later.",
                    headers={"Retry-After": str(retry_after)},
                )

            q.append(now)

    def reset(self, key: str = None) -> None:
        """Resets tracking (used in test fixtures)."""
        with self._lock:
            if key:
                self._requests.pop(key, None)
            else:
                self._requests.clear()
            self._ops_since_prune = 0


# Default rate limiter for sensitive contact retrieval (10 requests per 60 seconds per user)
contact_rate_limiter = SlidingWindowRateLimiter(max_requests=10, window_seconds=60.0)
