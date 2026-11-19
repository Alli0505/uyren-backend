import re
from pathlib import Path

import yaml

from tests.ops.helpers import family_names

ALERTS = Path(__file__).resolve().parents[2] / "deploy" / "alerts.yml"
# Series Prometheus makes itself for every target; the app cannot export them.
PROMETHEUS_SERIES = {"up"}
SUFFIXES = {"counter": ("_total",), "histogram": ("_bucket", "_count", "_sum"), "gauge": ("",)}
METRIC_TOKEN = re.compile(r"\b(uyren_[a-z0-9_]+|up)\b")
LABEL_VALUES = re.compile(r'"[^"]*"')
EXPECTED = {
    "UyrenApiDown",
    "UyrenApi5xxRate",
    "UyrenApiSlow",
    "UyrenMissionTurnSlow",
    "UyrenGradingBacklog",
    "UyrenRemindersNotRunning",
    "UyrenRemindersErrors",
    "UyrenSocketRefusalSpike",
    "UyrenSocketInternalErrors",
    "UyrenAuthFailureSpike",
    "UyrenMetricsSourceDown",
    "UyrenSignInCodesFailing",
}


def rules() -> list[dict]:
    document = yaml.safe_load(ALERTS.read_text())
    return [rule for group in document["groups"] for rule in group["rules"]]


def exported_series(exposition: str) -> set[str]:
    return {
        name.removesuffix("_total") + suffix  # counters' TYPE lines may already carry `_total`
        for name, kind in family_names(exposition).items()
        for suffix in SUFFIXES.get(kind, ("",))
    }


async def test_every_alert_uses_only_metrics_the_api_exports(client):
    exported = exported_series((await client.get("/metrics")).text) | PROMETHEUS_SERIES

    for rule in rules():
        expression = LABEL_VALUES.sub('""', rule["expr"])  # label values are not metric names
        used = set(METRIC_TOKEN.findall(expression))
        assert used, rule["alert"]
        assert used <= exported, (rule["alert"], used - exported)


def test_every_alert_has_a_severity_and_a_summary():
    for rule in rules():
        assert rule["labels"]["severity"] in {"warning", "critical"}, rule["alert"]
        assert rule["annotations"]["summary"].strip(), rule["alert"]


def test_the_planned_alerts_are_all_there():
    names = [rule["alert"] for rule in rules()]

    assert set(names) == EXPECTED and len(names) == len(set(names))


def test_the_turn_latency_alert_matches_the_architecture_threshold():
    turn = next(rule for rule in rules() if rule["alert"] == "UyrenMissionTurnSlow")

    assert 'stage="reply"' in turn["expr"] and turn["expr"].rstrip().endswith("> 2.5")


def test_the_sign_in_code_alert_watches_503s_on_the_otp_route():
    rule = next(rule for rule in rules() if rule["alert"] == "UyrenSignInCodesFailing")

    assert 'route="/v1/auth/otp/request"' in rule["expr"] and 'status="503"' in rule["expr"]
