"""The API's Prometheus metrics (docs/hardening-v1.md). One registry per app: tests never share counters."""

import time

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, disable_created_metrics

disable_created_metrics()  # no `*_created` series: they double the exposition and nothing alerts on them

HTTP_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)
TURN_BUCKETS = (0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 6.0, 10.0, 20.0)
UNMATCHED_ROUTE = "<unmatched>"
# Error codes that mean somebody failed to prove who they are (HTTP responses and mission socket refusals).
AUTH_FAILURE_CODES = frozenset(
    {
        "token_invalid",  # not token_expired: expiry is normal refresh traffic
        "otp_invalid",
        "otp_expired",
        "otp_locked",
        "social_token_invalid",
        "unauthorized",
    }
)
ASSESSMENT_STATUSES = ("queued", "running", "done", "partial", "blocked")
REMINDER_OUTCOMES = ("due", "sent", "failed", "skipped", "errors")
SOURCES = ("db", "redis")


class Metrics:
    def __init__(self) -> None:
        self.registry = registry = CollectorRegistry()
        self.http_requests = Counter(
            "uyren_http_requests",
            "HTTP requests by route template and status",
            ["method", "route", "status"],
            registry=registry,
        )
        self.http_duration = Histogram(
            "uyren_http_request_duration_seconds",
            "HTTP request duration by route template",
            ["method", "route"],
            buckets=HTTP_BUCKETS,
            registry=registry,
        )
        self.auth_failures = Counter(
            "uyren_auth_failures", "Failed sign-ins and refused credentials", ["reason"], registry=registry
        )
        self.sockets_active = Gauge(
            "uyren_mission_sockets_active", "Mission sockets open now", registry=registry
        )
        self.missions_started = Counter("uyren_missions_started", "Missions started", registry=registry)
        self.missions_finished = Counter(
            "uyren_missions_finished", "Missions that reached mission_end", registry=registry
        )
        self.turn_seconds = Histogram(
            "uyren_mission_turn_seconds",
            "Seconds from turn_end: stt (transcript), reply (Dana's final text), total (with audio)",
            ["stage"],
            buckets=TURN_BUCKETS,
            registry=registry,
        )
        self.socket_refusals = Counter(
            "uyren_mission_socket_refusals",
            "Mission sockets closed with an error",
            ["code"],
            registry=registry,
        )
        self.stt_failures = Counter(
            "uyren_mission_stt_failures", "Turns dropped because the speech service failed", registry=registry
        )
        self.assessments = Gauge(
            "uyren_assessments",
            "Assessments open now, and finished in the last hour, by status",
            ["status"],
            registry=registry,
        )
        self.assessment_oldest_open = Gauge(
            "uyren_assessments_oldest_open_age_seconds",
            "Age of the oldest queued or running assessment",
            registry=registry,
        )
        self.reminders_last_run = Gauge(
            "uyren_reminders_last_run_timestamp_seconds",
            "When the last reminder run finished (0: none recorded)",
            registry=registry,
        )
        self.reminders_learners = Gauge(
            "uyren_reminders_last_run_learners",
            "Learners of the last reminder run by outcome",
            ["outcome"],
            registry=registry,
        )
        self.reminders_disabled = Gauge(
            "uyren_reminders_last_run_devices_disabled",
            "Devices disabled by the last reminder run",
            registry=registry,
        )
        self.feedback = Counter(
            "uyren_feedback_received", "Feedback sent from the app", ["platform"], registry=registry
        )
        self.source_up = Gauge(
            "uyren_metrics_source_up", "Whether scrape-time queries worked", ["source"], registry=registry
        )
        Gauge("uyren_api_start_time_seconds", "When this API process started", registry=registry).set(
            time.time()
        )
        for status in ASSESSMENT_STATUSES:
            self.assessments.labels(status=status)
        for outcome in REMINDER_OUTCOMES:
            self.reminders_learners.labels(outcome=outcome)
        for source in SOURCES:
            self.source_up.labels(source=source).set(1)

    def observe_http(
        self, method: str, route: str, status: int, seconds: float, error_code: str | None
    ) -> None:
        self.http_requests.labels(method=method, route=route, status=str(status)).inc()
        self.http_duration.labels(method=method, route=route).observe(seconds)
        if error_code in AUTH_FAILURE_CODES:
            self.auth_failures.labels(reason=error_code).inc()


class MissionMetrics:
    """The mission socket's observer (`MissionObserver` in app/modules/mission/session.py)."""

    def __init__(self, metrics: Metrics) -> None:
        self._m = metrics

    def socket_opened(self) -> None:
        self._m.sockets_active.inc()

    def socket_closed(self) -> None:
        self._m.sockets_active.dec()

    def refused(self, code: str) -> None:
        self._m.socket_refusals.labels(code=code).inc()
        if code in AUTH_FAILURE_CODES:
            self._m.auth_failures.labels(reason=code).inc()

    def mission_started(self) -> None:
        self._m.missions_started.inc()

    def mission_finished(self) -> None:
        self._m.missions_finished.inc()

    def stt_failed(self) -> None:
        self._m.stt_failures.inc()

    def turn_timed(self, stt_ms: int, reply_ms: int, total_ms: int) -> None:
        for stage, ms in (("stt", stt_ms), ("reply", reply_ms), ("total", total_ms)):
            self._m.turn_seconds.labels(stage=stage).observe(ms / 1000)
