"""Additive mission telemetry. EventLedger stays the record of what happened.

The only exporter this module calls is the official OpenTelemetry SDK
in-memory span exporter. In SDK 1.45.2 that class lives in
opentelemetry.sdk.trace.export.in_memory_span_exporter and is not re-exported
by the parent package. This module does not invent spans, does not open a
socket, and does not write a second ledger. A missing SDK leaves the mission
result intact and reports NEEDS_APPROVAL.
"""
from __future__ import annotations

ALLOWED_FIELDS = (
    "mission_id",
    "task_id",
    "capability_id",
    "executor",
    "state",
    "duration_seconds",
    "attempts",
    "check_result",
    "error_class",
    "numeric_cost",
    "application_executed",
)
_SDK_VERSION = "1.45.2"


def sdk_installed() -> bool:
    try:
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import (  # noqa: F401
            InMemorySpanExporter,
        )
    except ModuleNotFoundError:
        return False
    return True


def observe_mission(raw: dict) -> dict:
    """Project a mission outcome. No document text and no network export."""
    fields = _project(raw)
    if not sdk_installed():
        return {
            "status": "NEEDS_APPROVAL",
            "code": "SDK_ABSENT",
            "sdk": f"opentelemetry-sdk=={_SDK_VERSION}",
            "exporter": None,
            "network": False,
            "spans": [],
            "sdk_executed": False,
            "ledger_written": False,
            "fields": fields,
        }
    try:
        spans = _export_with_sdk(fields)
    except Exception as exc:
        return {
            "status": "BLOCKED",
            "code": "TELEMETRY_FAILED",
            "error_class": type(exc).__name__,
            "exporter": None,
            "network": False,
            "spans": [],
            "sdk_executed": False,
            "ledger_written": False,
            "fields": fields,
        }
    return {
        "status": "EXPORTED_MEMORY",
        "code": "SDK_MEMORY",
        "sdk": f"opentelemetry-sdk=={_SDK_VERSION}",
        "exporter": "InMemorySpanExporter",
        "network": False,
        "spans": spans,
        "sdk_executed": True,
        "ledger_written": False,
        "fields": fields,
    }


def _project(raw: dict) -> dict:
    projected = {}
    for key in ALLOWED_FIELDS:
        projected[key] = _safe(key, raw.get(key))
    if projected["numeric_cost"] in (None, ""):
        projected["numeric_cost"] = "UNKNOWN"
    return projected


def _safe(key: str, value):
    if key == "duration_seconds":
        return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
    if key == "attempts":
        return value if isinstance(value, int) and not isinstance(value, bool) else 0
    if key == "application_executed":
        return bool(value)
    if key == "numeric_cost":
        return "UNKNOWN"
    if not isinstance(value, str) or not value or len(value) > 80:
        return None
    lowered = value.lower()
    if any(marker in lowered for marker in ("prompt", "secret", "token", "password", "bearer")):
        return None
    if "\\" in value or "/" in value or "://" in value:
        return None
    return value


def _export_with_sdk(fields: dict) -> list[dict]:
    """Official SDK only. One local provider per call, then it shuts down.

    The provider is not registered as the process tracer. Each call therefore
    exports a new span. The SDK does not deduplicate repeated observations.
    """
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.trace import Status, StatusCode

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("nexus.mission", "jv-orch-09")
    with tracer.start_as_current_span("mission.plan_consult") as span:
        for key, value in fields.items():
            if value is not None:
                span.set_attribute("nexus." + key, value)
        if fields.get("check_result") == "STOP":
            label = fields.get("error_class") if isinstance(fields.get("error_class"), str) else "STOP"
            span.set_status(Status(StatusCode.ERROR, label))
        else:
            span.set_status(Status(StatusCode.OK))
    finished = exporter.get_finished_spans()
    provider.shutdown()
    return [_readable(span) for span in finished]


def _readable(span) -> dict:
    return {
        "name": span.name,
        "trace_id": format(span.context.trace_id, "032x"),
        "span_id": format(span.context.span_id, "016x"),
        "status": span.status.status_code.name,
        "attributes": {
            str(key): _plain(span.attributes[key])
            for key in span.attributes
            if str(key).startswith("nexus.")
        },
    }


def _plain(value):
    if isinstance(value, bool) or isinstance(value, int) or isinstance(value, float) or isinstance(value, str):
        return value
    return str(value)
