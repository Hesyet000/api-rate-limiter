import time
import redis.asyncio as aioredis
from redis.asyncio import ConnectionPool
from typing import Optional
from app.config import settings

# ─────────────────────────────────────────────
# Connection Pool
# ─────────────────────────────────────────────
_pool: Optional[ConnectionPool] = None

def get_pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            max_connections=50,
            decode_responses=True,
        )
    return _pool

def get_redis() -> aioredis.Redis:
    return aioredis.Redis(connection_pool=get_pool())

# ─────────────────────────────────────────────
# Lua Script — atomic read + refill + consume
# ─────────────────────────────────────────────
RATE_LIMIT_SCRIPT = """
local key          = KEYS[1]
local capacity     = tonumber(ARGV[1])
local refill_rate  = tonumber(ARGV[2])
local now          = tonumber(ARGV[3])
local ttl          = tonumber(ARGV[4])

local data = redis.call('HMGET', key, 'tokens', 'last_refill')
local current_tokens = tonumber(data[1])
local last_refill    = tonumber(data[2])

if current_tokens == nil then
    current_tokens = capacity
    last_refill    = now
end

local elapsed       = now - last_refill
local tokens_to_add = elapsed * refill_rate
local new_tokens    = math.min(current_tokens + tokens_to_add, capacity)

local allowed = 0
if new_tokens >= 1.0 then
    new_tokens = new_tokens - 1.0
    allowed    = 1
end

redis.call('HSET', key, 'tokens', tostring(new_tokens), 'last_refill', tostring(now))
redis.call('EXPIRE', key, ttl)

return { allowed, tostring(new_tokens) }
"""

# ─────────────────────────────────────────────
# Public interface
# ─────────────────────────────────────────────
async def check_rate_limit(client_id: str) -> dict:
    key          = f"rate_limit:{client_id}"
    capacity     = float(settings.default_rate_limit * settings.burst_multiplier)
    refill_rate  = settings.default_rate_limit / settings.default_window_seconds
    now          = time.time()
    ttl          = settings.default_window_seconds * 2

    try:
        r = get_redis()
        result = await r.eval(
            RATE_LIMIT_SCRIPT,
            1,
            key,
            str(capacity),
            str(refill_rate),
            str(now),
            str(ttl),
        )
        allowed       = bool(int(result[0]))
        tokens_remaining = float(result[1])

        reset_after = 0.0
        if not allowed:
            reset_after = round((1.0 - tokens_remaining) / refill_rate, 2)

        return {
            "allowed":           allowed,
            "client_id":         client_id,
            "tokens_remaining":  round(tokens_remaining, 2),
            "limit":             settings.default_rate_limit,
            "reset_after_seconds": reset_after,
        }

    except Exception as e:
        # Fail open — if Redis is down, let the request through
        # and log the error so you know Redis needs attention
        print(f"[WARN] Redis error for {client_id}: {e} — failing open")
        return {
            "allowed":           True,
            "client_id":         client_id,
            "tokens_remaining":  float(settings.default_rate_limit),
            "limit":             settings.default_rate_limit,
            "reset_after_seconds": 0.0,
        }

async def get_client_state(client_id: str) -> Optional[dict]:
    key = f"rate_limit:{client_id}"
    try:
        r = get_redis()
        data = await r.hgetall(key)
        if not data:
            return None
        return {
            "client_id":   client_id,
            "tokens":      round(float(data["tokens"]), 2),
            "last_refill": float(data["last_refill"]),
        }
    except Exception:
        return None

async def reset_client(client_id: str) -> bool:
    key = f"rate_limit:{client_id}"
    try:
        r = get_redis()
        await r.delete(key)
        return True
    except Exception:
        return False
