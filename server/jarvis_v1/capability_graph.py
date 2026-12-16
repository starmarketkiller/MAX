"""Read-only view over the existing skill and agent registries.

The registries stay authoritative. This module does not copy their
definitions into a second store, does not grant permissions, and does not
start a provider. The mission-plan reader is linked here because the
function already exists and the skill registry does not represent it.
"""
from __future__ import annotations

import json
from pathlib import Path

from jarvis_v1.local_operations import SkillRegistry
from orchestrator_v1.core import capability as agent_capability

REGISTRY_RESOLUTION_TEST = "server/tests/test_local_operations_unification_v1.py"
PLAN_BEHAVIOR_TEST = "server/tests/test_jv_orch_05a_mission_planner.py"
PLAN_EXECUTION_TEST = "server/tests/test_jv_orch_07_verified_execution.py"
PLAN_PROVIDER_ID = "workflow:plan_consult"
PLAN_CAPABILITY_ID = "mission_plan_consult"
MCP_PROVIDER_ID = "mcp:plan_consult"
MCP_SDK_VERSION = "2.3.0"
MCP_BEHAVIOR_TEST = "server/tests/test_jv_orch_08_mcp_pilot.py"
OTEL_PROVIDER_ID = "otel:mission_trace"
OTEL_CAPABILITY_ID = "mission_observability"
OTEL_SDK_VERSION = "1.45.2"
SPECIALIST_PROVIDER_ID = "local:ministral_review"
SPECIALIST_CAPABILITY_ID = "engineering_module_review"


def agent_registry_path() -> Path:
    return Path(agent_capability.__file__).resolve().parents[1] / "agent_capability_registry_v1.json"


def load_agent_registry_document(path: Path | None = None) -> dict:
    source = path or agent_registry_path()
    return json.loads(source.read_text(encoding="utf-8"))


def _evidence(*, declared: bool, observed: bool, tested: bool, available: bool,
              blocked: str | None, unknown: str | None) -> dict:
    if available and unknown:
        raise ValueError("UNKNOWN cannot be recorded as AVAILABLE")
    return {
        "declared": declared,
        "observed": observed,
        "tested": tested,
        "available": available,
        "blocked": blocked,
        "unknown": unknown,
    }


def _cost(declared_class: str | None) -> dict:
    return {"numeric": "UNKNOWN", "declared_class": declared_class or "UNKNOWN"}


def build_capability_graph(project_root: Path, agent_document: dict | None = None,
                           agent_source: str | None = None) -> dict:
    """Derive nodes from the live registries. Unknown stays unknown."""
    root = Path(project_root)
    skills = SkillRegistry(root)
    skill_rows = skills.list()
    document = agent_document if agent_document is not None else load_agent_registry_document()
    payload = document.get("payload") or {}
    agents = list(payload.get("agents") or [])
    source = agent_source or str(agent_registry_path())

    providers = []
    links = []
    by_capability: dict[str, list[str]] = {}

    for row in skill_rows:
        provider_id = f"skill:{row['skill_id']}"
        observed = bool(row.get("available"))
        registry_resolution_tested = row["skill_id"] == "mql5-engineering"
        providers.append({
            "provider_id": provider_id,
            "kind": "skill",
            "name": row["skill_id"],
            "source": {
                "registry": "SkillRegistry.CANONICAL",
                "relative_path": row["source"],
                "declared_version": row["version"],
            },
            "trust_level": row["trust_level"],
            "permissions": {
                "tools": list(row["required_tools"]),
                "contexts": list(row["allowed_contexts"]),
                "verifier": row["verifier"],
            },
            "side_effects": ["read_file"] if row["required_tools"] == ["read_file"] else list(row["required_tools"]),
            "cost": _cost(None),
            "evidence": _evidence(
                declared=True,
                observed=observed,
                tested=False,
                available=False,
                blocked=None if observed else "SKILL_PATH_ABSENT",
                unknown="skill file behavior was not executed",
            ),
            "registry_resolution_tested": registry_resolution_tested,
            "execution_authorized": False,
            "test_ref": REGISTRY_RESOLUTION_TEST if registry_resolution_tested else None,
        })
        for capability in row["capabilities"]:
            by_capability.setdefault(capability, []).append(provider_id)
            links.append({
                "capability_id": capability,
                "provider_id": provider_id,
                "permissions": list(row["required_tools"]),
                "source": "SkillRegistry.CANONICAL",
            })

    for agent in agents:
        provider_id = f"agent:{agent['agent_id']}"
        availability = agent.get("availability")
        blocked = None if availability == "ONLINE" else "PROVIDER_UNAVAILABLE"
        local = agent.get("local_or_remote") == "LOCAL"
        providers.append({
            "provider_id": provider_id,
            "kind": "agent",
            "name": agent["agent_id"],
            "source": {
                "registry": "agent_capability_registry_v1.json",
                "path": source,
                "generated_at": document.get("generated_at"),
                "declared_version": payload.get("schema_version"),
            },
            "trust_level": agent.get("trust_level"),
            "permissions": {
                "file_access": agent.get("file_access"),
                "terminal_access": agent.get("terminal_access"),
                "mt5_access": agent.get("mt5_access"),
                "allowed_task_types": list(agent.get("allowed_task_types") or []),
                "forbidden_task_types": list(agent.get("forbidden_task_types") or []),
            },
            "side_effects": [agent.get("file_access") or "UNKNOWN"],
            "cost": _cost(agent.get("cost_class")),
            "declared_availability": availability,
            "local": local,
            "evidence": _evidence(
                declared=True,
                observed=True,
                tested=False,
                available=False,
                blocked=blocked,
                unknown="provider environment was not probed" if availability == "ONLINE" else None,
            ),
            "registry_resolution_tested": False,
            "execution_authorized": False,
            "test_ref": None,
        })
        for capability in agent.get("capabilities") or []:
            by_capability.setdefault(capability, []).append(provider_id)
            links.append({
                "capability_id": capability,
                "provider_id": provider_id,
                "permissions": [agent.get("file_access") or "UNKNOWN"],
                "source": "agent_capability_registry_v1.json",
            })

    _attach_plan_reader(project_root, providers, links, by_capability)
    _attach_mcp_plan_transport(project_root, providers, links, by_capability)
    _attach_observability(root, providers, links, by_capability)
    _attach_local_specialist(providers, links, by_capability)
    _attach_desktop_executors(root, providers, links, by_capability)

    capabilities = []
    for capability_id in sorted(by_capability):
        provider_ids = sorted(set(by_capability[capability_id]))
        permission_sets = []
        for link in links:
            if link["capability_id"] == capability_id and link["provider_id"] in provider_ids:
                permission_sets.append(tuple(link["permissions"]))
        conflict = len(set(permission_sets)) > 1
        capabilities.append({
            "capability_id": capability_id,
            "providers": provider_ids,
            "permission_conflict": conflict,
            "granted_permissions": [],
            "source": {
                PLAN_CAPABILITY_ID: "jarvis_v1.mission_planner.consult_plan",
                OTEL_CAPABILITY_ID: "jarvis_v1.mission_telemetry",
            }.get(capability_id, "derived_from_registries"),
        })

    return {
        "schema": "nexus-capability-graph-v1",
        "authoritative_registries": ["SkillRegistry", "agent_capability_registry_v1.json"],
        "execution_authorized": False,
        "capabilities": capabilities,
        "providers": providers,
        "links": links,
    }


def _attach_plan_reader(project_root, providers, links, by_capability) -> None:
    """Link the existing plan reader. This does not register a new skill."""
    from jarvis_v1.mission_planner import _load_exact, production_plan_sources

    sources = production_plan_sources()
    reads: list[Path] = []
    _master, master_code = _load_exact(sources.master, sources.expected_master_sha256, reads)
    _report, report_code = _load_exact(sources.report, sources.expected_report_sha256, reads)
    available = master_code == "OK" and report_code == "OK"
    blocked = None if available else master_code if master_code != "OK" else report_code
    root = Path(project_root)
    tested = (root / PLAN_BEHAVIOR_TEST).is_file() and (root / PLAN_EXECUTION_TEST).is_file()
    providers.append({
        "provider_id": PLAN_PROVIDER_ID,
        "kind": "workflow",
        "name": "consult_plan",
        "source": {
            "module": "jarvis_v1.mission_planner",
            "function": "consult_plan",
            "paths": "server_fixed",
        },
        "trust_level": "SERVER_FUNCTION",
        "permissions": {
            "tools": ["read_file"],
            "file_access": "READ",
            "terminal_access": False,
            "mt5_access": False,
        },
        "side_effects": ["read"],
        "cost": _cost("LOCAL_COMPUTE"),
        "declared_availability": "IN_PROCESS" if available else "SOURCE_UNAVAILABLE",
        "local": True,
        "evidence": _evidence(
            declared=True,
            observed=available,
            tested=tested,
            available=available,
            blocked=blocked,
            unknown=None,
        ),
        "registry_resolution_tested": False,
        "execution_authorized": False,
        "test_ref": [PLAN_BEHAVIOR_TEST, PLAN_EXECUTION_TEST],
    })
    by_capability.setdefault(PLAN_CAPABILITY_ID, []).append(PLAN_PROVIDER_ID)
    links.append({
        "capability_id": PLAN_CAPABILITY_ID,
        "provider_id": PLAN_PROVIDER_ID,
        "permissions": ["read_file"],
        "source": "jarvis_v1.mission_planner.consult_plan",
    })


def _mcp_sdk_version() -> str | None:
    try:
        from importlib.metadata import version
        return version("mcp")
    except Exception:
        return None


def _attach_mcp_plan_transport(project_root, providers, links, by_capability) -> None:
    """Register the stdio transport only when the pinned SDK is installed.

    The transport calls the existing plan reader. It does not authorize execution
    and it is not selected by the in-process run command.
    """
    from jarvis_v1.mission_planner import _load_exact, production_plan_sources

    installed = _mcp_sdk_version()
    sources = production_plan_sources()
    reads: list[Path] = []
    _master, master_code = _load_exact(sources.master, sources.expected_master_sha256, reads)
    _report, report_code = _load_exact(sources.report, sources.expected_report_sha256, reads)
    documents_ok = master_code == "OK" and report_code == "OK"
    version_ok = installed == MCP_SDK_VERSION
    available = version_ok and documents_ok
    if installed is None:
        blocked = "PACKAGE_ABSENT"
    elif not version_ok:
        blocked = "VERSION_MISMATCH"
    elif not documents_ok:
        blocked = master_code if master_code != "OK" else report_code
    else:
        blocked = None
    root = Path(project_root)
    tested = (root / MCP_BEHAVIOR_TEST).is_file() and (root / PLAN_BEHAVIOR_TEST).is_file()
    providers.append({
        "provider_id": MCP_PROVIDER_ID,
        "kind": "mcp",
        "name": "consult_mission_plan",
        "source": {
            "module": "jarvis_v1.plan_mcp_server",
            "function": "consult_plan",
            "sdk": f"mcp=={installed}" if installed else "mcp absent",
            "transport": "stdio",
            "network": False,
        },
        "trust_level": "SERVER_FUNCTION",
        "permissions": {
            "tools": ["read_file"],
            "file_access": "READ",
            "terminal_access": False,
            "mt5_access": False,
        },
        "side_effects": ["read"],
        "cost": _cost("LOCAL_COMPUTE"),
        "declared_availability": "INSTALLED" if available else "UNAVAILABLE",
        "local": True,
        "evidence": _evidence(
            declared=True,
            observed=available,
            tested=tested,
            available=available,
            blocked=blocked,
            unknown=None,
        ),
        "registry_resolution_tested": False,
        "execution_authorized": False,
        "test_ref": MCP_BEHAVIOR_TEST,
    })
    by_capability.setdefault(PLAN_CAPABILITY_ID, []).append(MCP_PROVIDER_ID)
    links.append({
        "capability_id": PLAN_CAPABILITY_ID,
        "provider_id": MCP_PROVIDER_ID,
        "permissions": ["read_file"],
        "source": "jarvis_v1.plan_mcp_server",
    })


def _attach_observability(project_root, providers, links, by_capability) -> None:
    """Record the official SDK gate. The API alone is not a working pipeline."""
    from jarvis_v1.mission_telemetry import sdk_installed

    installed = sdk_installed()
    verified = installed and (Path(project_root) / "server/tests/test_jv_orch_09_otel_gate.py").is_file()
    if verified:
        declared, blocked, unknown = "AVAILABLE_TESTED", None, None
        observed = tested = available = True
    elif installed:
        declared, blocked = "INSTALLED_UNVERIFIED", None
        unknown = "SDK import succeeded and no span was verified"
        observed = tested = available = False
    else:
        declared, blocked, unknown = "NEEDS_APPROVAL", "SDK_ABSENT", None
        observed = tested = available = False
    providers.append({
        "provider_id": OTEL_PROVIDER_ID,
        "kind": "telemetry",
        "name": "mission_trace",
        "source": {
            "module": "jarvis_v1.mission_telemetry",
            "sdk": f"opentelemetry-sdk=={OTEL_SDK_VERSION}",
            "exporter": "InMemorySpanExporter" if installed else None,
            "network": False,
        },
        "trust_level": "SERVER_FUNCTION",
        "permissions": {
            "tools": [],
            "file_access": "NONE",
            "terminal_access": False,
            "mt5_access": False,
        },
        "side_effects": ["observe"],
        "cost": _cost("LOCAL_COMPUTE"),
        "declared_availability": declared,
        "local": True,
        "evidence": _evidence(
            declared=True,
            observed=observed,
            tested=tested,
            available=available,
            blocked=blocked,
            unknown=unknown,
        ),
        "registry_resolution_tested": False,
        "execution_authorized": False,
        "test_ref": "server/tests/test_jv_orch_09_otel_gate.py",
    })
    by_capability.setdefault(OTEL_CAPABILITY_ID, []).append(OTEL_PROVIDER_ID)
    links.append({
        "capability_id": OTEL_CAPABILITY_ID,
        "provider_id": OTEL_PROVIDER_ID,
        "permissions": [],
        "source": "jarvis_v1.mission_telemetry",
    })


def _attach_local_specialist(providers, links, by_capability) -> None:
    """Register the review model from a live probe. Presence is not execution."""
    from jarvis_v1.engineering_specialist import MODEL_NAME, executor_status

    status = executor_status()
    state = status.get("state") or "UNKNOWN"
    if state == "AVAILABLE":
        observed = available = True
        blocked = unknown = None
    elif state == "UNKNOWN":
        observed = available = False
        blocked = None
        unknown = status.get("reason") or "PROBE_FAILED"
    else:
        observed = available = False
        blocked = status.get("reason") or "BLOCKED_LOCAL_EXECUTOR"
        unknown = None
    providers.append({
        "provider_id": SPECIALIST_PROVIDER_ID,
        "kind": "local_model",
        "name": "engineering_module_review",
        "source": {
            "module": "jarvis_v1.engineering_specialist",
            "model": MODEL_NAME,
            "digest": status.get("digest"),
            "version": status.get("version"),
            "network": False,
        },
        "trust_level": "LOCAL_PROCESS",
        "permissions": {
            "tools": [],
            "file_access": "NONE",
            "terminal_access": False,
            "mt5_access": False,
        },
        "side_effects": ["read"],
        "cost": _cost("LOCAL_COMPUTE"),
        "declared_availability": state,
        "local": True,
        "evidence": _evidence(
            declared=True,
            observed=observed,
            tested=False,
            available=available,
            blocked=blocked,
            unknown=unknown,
        ),
        "registry_resolution_tested": False,
        "execution_authorized": False,
        "coding_agent": False,
        "test_ref": "server/tests/test_jv_orch_14_local_specialist.py",
    })
    by_capability.setdefault(SPECIALIST_CAPABILITY_ID, []).append(SPECIALIST_PROVIDER_ID)
    links.append({
        "capability_id": SPECIALIST_CAPABILITY_ID,
        "provider_id": SPECIALIST_PROVIDER_ID,
        "permissions": [],
        "source": "jarvis_v1.engineering_specialist",
    })


DESKTOP_MANIFEST = "contracts/desktop_capabilities_v1.json"


def _attach_desktop_executors(root, providers, links, by_capability) -> None:
    """WF-06 / item 5: the canonical slot for desktop capabilities. Data-driven from a DECLARED manifest; no manifest, no provider (absence is not UNKNOWN
    availability). Whatever the manifest claims, a desktop provider is registered as declared-only, execution NOT authorised, no permissions granted:
    availability, testing and authorisation come only from the original authorisation path (jarvis_v1.desktop_executor_contract)."""
    from jarvis_v1.desktop_executor_contract import load_manifest

    manifest = load_manifest(Path(root) / DESKTOP_MANIFEST)
    for row in manifest:
        pid = "desktop:" + row["id"]
        providers.append({
            "provider_id": pid, "kind": "desktop_executor", "name": row["id"],
            "source": {"repository": row["source_repository"], "commit": row["source_commit"], "network": "provider_network_possible" in row["side_effects"]},
            "trust_level": "EXTERNAL_UNQUALIFIED",
            "permissions": {"tools": [], "file_access": "NONE", "terminal_access": False, "mt5_access": False},
            "side_effects": sorted(row["side_effects"]), "cost": _cost("LOCAL_COMPUTE"),
            "declared_availability": "DECLARED_ONLY", "local": True,
            "evidence": _evidence(declared=True, observed=False, tested=False, available=False, blocked="NOT_QUALIFIED", unknown=None),
            "registry_resolution_tested": False, "execution_authorized": False, "coding_agent": False,
            "test_ref": "server/tests/test_desktop_contract_wf06.py",
        })
        for capability in row["capabilities"]:
            by_capability.setdefault(capability, []).append(pid)
            links.append({"capability_id": capability, "provider_id": pid, "permissions": [], "source": "contracts/desktop_capabilities_v1.json"})


def provider_index(graph: dict) -> dict[str, dict]:
    return {row["provider_id"]: row for row in graph["providers"]}


def capability_index(graph: dict) -> dict[str, dict]:
    return {row["capability_id"]: row for row in graph["capabilities"]}
