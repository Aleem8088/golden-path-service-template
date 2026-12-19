"""Prometheus metrics (RED: rate, errors, duration) for the HTTP server.

Labels use the matched route template (``/api/v1/items/{item_id}``), never
the raw path, so a scan of random URLs cannot explode series cardinality.
"""

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

# Buckets chosen around the default latency SLO threshold (500ms) in slo.yaml.
LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)

HTTP_REQUESTS = Counter(
    "http_requests_total",
    "HTTP requests handled, by route and status code.",
    ["method", "route", "status_code"],
)
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "Time spent handling HTTP requests.",
    ["method", "route"],
    buckets=LATENCY_BUCKETS,
)
HTTP_IN_FLIGHT = Gauge(
    "http_requests_in_flight",
    "HTTP requests currently being handled.",
)
BUILD_INFO = Gauge(
    "app_build_info",
    "Always 1; labels carry the running version.",
    ["service", "version", "environment"],
)

UNMATCHED_ROUTE = "<unmatched>"


def render_latest() -> tuple[bytes, str]:
    """Return the exposition payload and its content type."""
    return generate_latest(), CONTENT_TYPE_LATEST
