# API Rate Limiter

A rate limiting service built with FastAPI, Redis, and the Token Bucket algorithm. Enforces per-client request limits with sub-millisecond overhead.

## Performance

| Metric | Result |
|---|---|
| Avg rate-check overhead | 0.532ms |
| Max overhead under load | 2.019ms |
| Requests handled (load test) | 229,494 |
| Server errors | 0 |

## How it works

Every request passes through a middleware layer before reaching any endpoint. The middleware extracts the client IP, runs an atomic Lua script in Redis to check and update the token bucket, then either forwards the request or returns a 429.

The token bucket refills continuously at `rate_limit / window_seconds` tokens per second. Clients can burst up to `rate_limit × burst_multiplier` requests before hitting the sustained limit — no hard window resets, no boundary spike attacks.

The read → refill → consume → write sequence runs as a single atomic operation inside Redis, which eliminates the race condition you'd get from doing those steps separately in Python.

## Project structure

```
app/
├── config.py         # pydantic settings, reads from .env
├── limiter.py        # token bucket logic — pure Python, no dependencies
├── redis_client.py   # connection pool + Lua script
└── main.py           # FastAPI app, middleware, endpoints

tests/
└── test_limiter.py   # 11 unit tests

locustfile.py         # load test — 500 concurrent clients with unique IPs
```

## Endpoints

| Endpoint | Rate limited | Description |
|---|---|---|
| `GET /api/data` | yes | demo protected endpoint |
| `GET /api/me` | yes | your current token balance |
| `GET /health` | no | server status |
| `GET /stats` | no | live allowed/blocked counts |
| `GET /metrics` | no | overhead timings, config |

Every response includes rate limit headers:

```
X-RateLimit-Limit: 100
X-RateLimit-Remaining: 87
Retry-After: 4.2
```

## Setup

Requires Python 3.9+ and a running Redis instance.

```bash
git clone git@github.com:Hesyet000/api-rate-limiter.git
cd api-rate-limiter

python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env   # adjust values if needed
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

## Configuration

Set via `.env`:

```
DEFAULT_RATE_LIMIT=100        # requests per window
DEFAULT_WINDOW_SECONDS=60     # window size
BURST_MULTIPLIER=2            # max burst = rate_limit × this
REDIS_HOST=localhost
REDIS_PORT=6379
```

## Tests

```bash
pytest tests/ -v
# 11 passed in 0.03s
```

## Load testing

```bash
locust -f locustfile.py --host=http://localhost:8000
# open http://localhost:8089
```

Each simulated user gets a unique IP via `X-Forwarded-For` so clients don't share a bucket.

## Stack

FastAPI · Redis · hiredis · Pydantic · Locust · pytest
