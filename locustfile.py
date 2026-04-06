import json
from locust import HttpUser, task, between, events
from locust.runners import MasterRunner

# ─────────────────────────────────────────────
# Simulated user behavior
# ─────────────────────────────────────────────
class RateLimitedUser(HttpUser):
    # Each user waits 0.1 to 0.5 seconds between requests
    # This controls how aggressive the load is
    wait_time = between(0.1, 0.5)

    @task(10)
    def hit_protected_endpoint(self):
        with self.client.get(
            "/api/data",
            catch_response=True,
            name="/api/data"
        ) as response:
            if response.status_code == 200:
                response.success()
            elif response.status_code == 429:
                # 429 is EXPECTED behavior — not a failure
                # Mark it success so Locust doesn't count it as an error
                response.success()
            else:
                response.failure(f"Unexpected status: {response.status_code}")

    @task(2)
    def check_my_stats(self):
        with self.client.get(
            "/api/me",
            catch_response=True,
            name="/api/me"
        ) as response:
            if response.status_code in (200, 429):
                response.success()
            else:
                response.failure(f"Unexpected status: {response.status_code}")

    @task(1)
    def check_health(self):
        with self.client.get(
            "/health",
            catch_response=True,
            name="/health"
        ) as response:
            if response.status_code == 200:
                response.success()
            else:
                response.failure(f"Health check failed: {response.status_code}")

# ─────────────────────────────────────────────
# Print live stats to terminal every 15 seconds
# ─────────────────────────────────────────────
@events.request.add_listener
def on_request(request_type, name, response_time, response_length,
               response, context, exception, start_time, url, **kwargs):
    pass  # individual request hook — reserved for future use

@events.test_start.add_listener
def on_test_start(environment, **kwargs):
    print("\n[Locust] Load test started — watch /stats endpoint for live data")
    print("[Locust] Open http://localhost:8089 for the Locust web UI\n")
