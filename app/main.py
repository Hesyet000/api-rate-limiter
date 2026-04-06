import time
import logging
from collections import defaultdict
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from app.redis_client import check_rate_limit, get_client_state, reset_client
from app.config import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="API Rate Limiter",
    description="Token bucket rate limiter using FastAPI and Redis",
    version="1.0.0",
)

# ─────────────────────────────────────────────
# In-memory stats tracker
# ─────────────────────────────────────────────
class StatsTracker:
    def __init__(self):
        self.total_allowed   = 0
        self.total_blocked   = 0
        self.blocked_clients = defaultdict(int)
        self.allowed_clients = defaultdict(int)
        self.overhead_samples = []
        self.started_at      = time.time()

    def record(self, client_id: str, allowed: bool, overhead_ms: float):
        if allowed:
            self.total_allowed += 1
            self.allowed_clients[client_id] += 1
        else:
            self.total_blocked += 1
            self.blocked_clients[client_id] += 1

        self.overhead_samples.append(overhead_ms)
        if len(self.overhead_samples) > 1000:
            self.overhead_samples.pop(0)

    def avg_overhead_ms(self) -> float:
        if not self.overhead_samples:
            return 0.0
        return round(sum(self.overhead_samples) / len(self.overhead_samples), 3)

    def max_overhead_ms(self) -> float:
        if not self.overhead_samples:
            return 0.0
        return round(max(self.overhead_samples), 3)

    def uptime_seconds(self) -> int:
        return int(time.time() - self.started_at)

stats = StatsTracker()

# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────
def get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host or "unknown"

def build_rate_limit_headers(result: dict) -> dict:
    return {
        "X-RateLimit-Limit":     str(result["limit"]),
        "X-RateLimit-Remaining": str(int(result["tokens_remaining"])),
        "X-RateLimit-Reset":     str(result["reset_after_seconds"]),
        "Retry-After":           str(result["reset_after_seconds"]),
    }

# ─────────────────────────────────────────────
# Middleware
# ─────────────────────────────────────────────
EXCLUDED_PATHS = {"/health", "/docs", "/openapi.json", "/redoc", "/stats", "/metrics"}

@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    if request.url.path in EXCLUDED_PATHS:
        return await call_next(request)

    client_ip  = get_client_ip(request)
    start_time = time.perf_counter()
    result     = await check_rate_limit(client_ip)
    overhead   = (time.perf_counter() - start_time) * 1000

    stats.record(client_ip, result["allowed"], overhead)
    headers = build_rate_limit_headers(result)

    if not result["allowed"]:
        logger.warning(
            f"BLOCKED  {client_ip} | "
            f"path={request.url.path} | "
            f"retry_after={result['reset_after_seconds']}s | "
            f"overhead={overhead:.2f}ms"
        )
        return JSONResponse(
            status_code=429,
            content={
                "error":       "Too Many Requests",
                "retry_after": result["reset_after_seconds"],
                "message":     f"Rate limit exceeded. Try again in {result['reset_after_seconds']}s",
            },
            headers=headers,
        )

    logger.info(
        f"ALLOWED  {client_ip} | "
        f"path={request.url.path} | "
        f"tokens_left={result['tokens_remaining']:.1f} | "
        f"overhead={overhead:.2f}ms"
    )

    response = await call_next(request)
    for key, value in headers.items():
        response.headers[key] = value
    return response

# ─────────────────────────────────────────────
# Existing endpoints
# ─────────────────────────────────────────────
@app.get("/health")
async def health():
    return {
        "status":  "ok",
        "version": "1.0.0",
        "uptime_seconds": stats.uptime_seconds(),
    }

@app.get("/api/data")
async def get_data(request: Request):
    client_ip = get_client_ip(request)
    return {
        "message": "success",
        "client":  client_ip,
        "data":    {"items": [1, 2, 3], "total": 3},
    }

@app.get("/api/me")
async def get_my_stats(request: Request):
    client_ip = get_client_ip(request)
    state     = await get_client_state(client_ip)
    if not state:
        return {"message": "No requests made yet from this IP"}
    return {
        "your_ip":          client_ip,
        "tokens_remaining": state["tokens"],
        "limit":            settings.default_rate_limit,
        "capacity":         settings.default_rate_limit * settings.burst_multiplier,
    }

# ─────────────────────────────────────────────
# Observability endpoints
# ─────────────────────────────────────────────
@app.get("/stats")
async def get_stats():
    total = stats.total_allowed + stats.total_blocked
    block_rate = (
        round(stats.total_blocked / total * 100, 1) if total > 0 else 0.0
    )
    return {
        "uptime_seconds":    stats.uptime_seconds(),
        "total_requests":    total,
        "allowed":           stats.total_allowed,
        "blocked":           stats.total_blocked,
        "block_rate_pct":    block_rate,
        "top_blocked_clients": dict(
            sorted(stats.blocked_clients.items(), key=lambda x: x[1], reverse=True)[:5]
        ),
        "top_active_clients": dict(
            sorted(stats.allowed_clients.items(), key=lambda x: x[1], reverse=True)[:5]
        ),
    }

@app.get("/metrics")
async def get_metrics():
    return {
        "rate_limiter": {
            "avg_overhead_ms": stats.avg_overhead_ms(),
            "max_overhead_ms": stats.max_overhead_ms(),
            "last_1000_samples": len(stats.overhead_samples),
        },
        "config": {
            "rate_limit":       settings.default_rate_limit,
            "window_seconds":   settings.default_window_seconds,
            "burst_multiplier": settings.burst_multiplier,
            "capacity":         settings.default_rate_limit * settings.burst_multiplier,
            "refill_rate":      round(settings.default_rate_limit / settings.default_window_seconds, 3),
        },
        "redis": {
            "host": settings.redis_host,
            "port": settings.redis_port,
        },
    }

@app.get("/stats/{client_id}")
async def get_client_stats(client_id: str):
    state = await get_client_state(client_id)
    if not state:
        return JSONResponse(
            status_code=404,
            content={"error": f"No data found for client: {client_id}"}
        )
    return {
        "client_id":        state["client_id"],
        "tokens_remaining": state["tokens"],
        "limit":            settings.default_rate_limit,
        
        "capacity":         settings.default_rate_limit * settings.burst_multiplier,
        "requests_allowed": stats.allowed_clients.get(client_id, 0),
        "requests_blocked": stats.blocked_clients.get(client_id, 0),
    }

@app.delete("/stats/reset/{client_id}")
async def reset_client_stats(client_id: str):
    success = await reset_client(client_id)
    if success:
        stats.blocked_clients.pop(client_id, None)
        stats.allowed_clients.pop(client_id, None)
        return {"message": f"Reset successful for {client_id}"}
    return JSONResponse(status_code=500, content={"error": "Reset failed"})
