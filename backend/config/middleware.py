from time import perf_counter


class RequestTimingMiddleware:
    """Expose Django request time so client/network delay can be separated."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        started_at = perf_counter()
        response = self.get_response(request)
        duration_ms = (perf_counter() - started_at) * 1000
        existing = response.get("Server-Timing", "")
        timing = f"django;dur={duration_ms:.1f}"
        response["Server-Timing"] = f"{existing}, {timing}" if existing else timing
        return response
