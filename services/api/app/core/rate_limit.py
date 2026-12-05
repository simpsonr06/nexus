"""In-memory sliding-window rate limiter for single-worker FastAPI deployments.

Limitation: State is process-local. For multi-worker or multi-replica deployments,
enforce rate limiting at an upstream reverse proxy or shared store.
"""

from __future__ import annotations

from collections import defaultdict, deque
import threading
import time

from fastapi import HTTPException, Request, status


class SlidingWindowRateLimiter:
    """Thread-safe per-key sliding-window rate limiter."""

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, max_requests: int, window_seconds: int) -> None:
        """Record a request or raise 429 Too Many Requests."""
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._buckets[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= max_requests:
                retry_after = max(1, int(window_seconds - (now - q[0])))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded. Please retry later.",
                    headers={"Retry-After": str(retry_after)},
                )
            q.append(now)


def rate_limit(scope: str, max_requests: int, window_seconds: int = 60):  # type: ignore[no-untyped-def]
    """FastAPI dependency enforcing rate limits when RATE_LIMIT_ENABLED is true."""

    def _dependency(request: Request) -> None:
        settings = getattr(request.app.state, "settings", None)
        if settings is not None and not settings.rate_limit_enabled:
            return
        limiter: SlidingWindowRateLimiter | None = getattr(
            request.app.state, "rate_limiter", None
        )
        if limiter is None:
            return
        client_host = request.client.host if request.client else "unknown"
        limiter.check(f"{scope}:{client_host}", max_requests=max_requests, window_seconds=window_seconds)

    return _dependency

