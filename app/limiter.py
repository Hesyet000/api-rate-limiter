import time
from dataclasses import dataclass

@dataclass
class RateLimitResult:
    allowed: bool
    tokens_remaining: float
    limit: int
    reset_after_seconds: float
    client_id: str

class TokenBucketLimiter:
    def __init__(self, rate_limit: int, window_seconds: int, burst_multiplier: int = 2):
        self.rate_limit = rate_limit
        self.window_seconds = window_seconds
        self.capacity = rate_limit * burst_multiplier
        self.refill_rate = rate_limit / window_seconds

    def check(self, client_id: str, current_tokens: float, last_refill: float) -> tuple[RateLimitResult, float]:
        now = time.time()
        elapsed = now - last_refill

        tokens_to_add = elapsed * self.refill_rate
        new_tokens = min(current_tokens + tokens_to_add, self.capacity)

        if new_tokens >= 1.0:
            new_tokens -= 1.0
            allowed = True
        else:
            allowed = False

        reset_after = (1.0 - new_tokens) / self.refill_rate if not allowed else 0.0

        result = RateLimitResult(
            allowed=allowed,
            tokens_remaining=new_tokens,
            limit=self.rate_limit,
            reset_after_seconds=round(reset_after, 2),
            client_id=client_id,
        )
        return result, new_tokens
