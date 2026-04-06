import time
import pytest
from app.limiter import TokenBucketLimiter, RateLimitResult

# ─────────────────────────────────────────────
# Fixtures
# ─────────────────────────────────────────────
@pytest.fixture
def limiter():
    return TokenBucketLimiter(rate_limit=10, window_seconds=60, burst_multiplier=2)

# ─────────────────────────────────────────────
# Tests
# ─────────────────────────────────────────────
def test_full_bucket_allows_request(limiter):
    result, remaining = limiter.check("client_1", current_tokens=20.0, last_refill=time.time())
    assert result.allowed is True
    assert remaining == 19.0

def test_empty_bucket_blocks_request(limiter):
    result, remaining = limiter.check("client_1", current_tokens=0.0, last_refill=time.time())
    assert result.allowed is False
    assert remaining == 0.0

def test_partial_bucket_allows_request(limiter):
    result, remaining = limiter.check("client_1", current_tokens=1.0, last_refill=time.time())
    assert result.allowed is True
    assert remaining == 0.0

def test_tokens_refill_over_time(limiter):
    # 30 seconds elapsed, refill_rate = 10/60 = 0.167 tokens/sec
    # tokens_added = 30 * 0.167 = 5.0
    result, remaining = limiter.check("client_1", current_tokens=0.0, last_refill=time.time() - 30)
    assert result.allowed is True
    assert remaining == pytest.approx(4.0, abs=0.1)

def test_tokens_never_exceed_capacity(limiter):
    # capacity = 10 * 2 = 20
    # Even after 9999 seconds, tokens should cap at 20
    result, remaining = limiter.check("client_1", current_tokens=0.0, last_refill=time.time() - 9999)
    assert result.allowed is True
    assert remaining == pytest.approx(19.0, abs=0.1)

def test_result_is_correct_type(limiter):
    result, _ = limiter.check("client_1", current_tokens=10.0, last_refill=time.time())
    assert isinstance(result, RateLimitResult)
    assert isinstance(result.allowed, bool)
    assert isinstance(result.tokens_remaining, float)
    assert isinstance(result.reset_after_seconds, float)

def test_reset_after_is_zero_when_allowed(limiter):
    result, _ = limiter.check("client_1", current_tokens=10.0, last_refill=time.time())
    assert result.allowed is True
    assert result.reset_after_seconds == 0.0

def test_reset_after_is_positive_when_blocked(limiter):
    result, _ = limiter.check("client_1", current_tokens=0.0, last_refill=time.time())
    assert result.allowed is False
    assert result.reset_after_seconds > 0.0

def test_different_clients_are_independent(limiter):
    # Client A has full bucket, client B has empty bucket
    result_a, _ = limiter.check("client_a", current_tokens=20.0, last_refill=time.time())
    result_b, _ = limiter.check("client_b", current_tokens=0.0,  last_refill=time.time())
    assert result_a.allowed is True
    assert result_b.allowed is False

def test_fractional_tokens_handled_correctly(limiter):
    # 0.5 tokens — not enough for a full request
    result, remaining = limiter.check("client_1", current_tokens=0.5, last_refill=time.time())
    assert result.allowed is False
    assert remaining == 0.5

def test_drain_bucket_completely(limiter):
    # Fire 20 requests sequentially draining a full bucket
    tokens = 20.0
    now = time.time()
    allowed_count = 0
    for _ in range(25):
        result, tokens = limiter.check("client_drain", current_tokens=tokens, last_refill=now)
        if result.allowed:
            allowed_count += 1
    # Exactly 20 should be allowed, 5 blocked
    assert allowed_count == 20
