"""Partial Agent Skills view of the two allowlisted NEXUS skills.

Frontmatter is data. The markdown body is not loaded and is not executed.
NEXUS permissions stay the authority. This module does not fetch skills.
"""
from __future__ import annotations

from pathlib import Path

from jarvis_v1.local_operations import SkillRegistry

SPEC_URL = "https://github.com/agentskills/agentskills"
SPEC_PAGE = "https://agentskills.io/specification.md"
SPEC_COMMIT = "83021e2be457a9b6679148719c1f6074f0ad975e"
SPEC_FIELDS = ("name", "description")
UNREPRESENTED = (
    "The markdown body is not represented and was not executed.",
    "Agent Skills does not grant a NEXUS permission, a sandbox, or an authorization.",
    "Optional spec fields other than name and description are recorded, not applied.",
)


def _frontmatter(text: str) -> tuple[dict[str, str], list[str]]:
    """Parse a single opening frontmatter block. Reject YAML tags."""
    notes = []
    if "\x00" in text:
        return {}, ["frontmatter contains a NUL"]
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, ["opening frontmatter marker is missing"]
    body_at = None
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            body_at = index
            break
    if body_at is None:
        return {}, ["closing frontmatter marker is missing"]
    fields: dict[str, str] = {}
    for line in lines[1:body_at]:
        if not line.strip():
            continue
        if line.lstrip().startswith(("-", "?", "!", "&", "*", "{", "[")):
            notes.append(f"ignored structured frontmatter line: {line.strip()[:80]}")
            continue
        if ":" not in line:
            notes.append("ignored frontmatter line without a colon")
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if value.startswith(("'", '"')) and value.endswith(("'", '"')) and len(value) >= 2:
            value = value[1:-1]
        if "!!" in key or "!!" in value:
            notes.append("ignored a YAML tag")
            continue
        if key in fields:
            notes.append(f"duplicate frontmatter key ignored: {key}")
            continue
        fields[key] = value
    if any(line.strip() for line in lines[body_at + 1:]):
        notes.append("markdown body was not loaded")
    return fields, notes


def adapt_skill(skill_id: str, nexus: dict, skill_text: str) -> dict:
    fields, notes = _frontmatter(skill_text)
    name = fields.get("name")
    description = fields.get("description")
    extra = sorted(key for key in fields if key not in SPEC_FIELDS)
    conflicts = []
    if name != skill_id:
        conflicts.append("frontmatter name does not match the NEXUS skill id")
    if description is not None and len(description) > 1024:
        conflicts.append("description exceeds the 1024 character limit in the consulted spec")
    external_tools = fields.get("allowed-tools")
    if external_tools and external_tools != " ".join(nexus["required_tools"]):
        conflicts.append("frontmatter allowed-tools does not grant tools")
    for key in ("permissions", "sandbox", "authorization", "tools"):
        if key in fields:
            conflicts.append(f"frontmatter {key} is not a NEXUS authorization")
    return {
        "skill_id": skill_id,
        "provenance": nexus["relative_path"],
        "agent_skills": {
            "name": name,
            "description": description,
            "spec": SPEC_URL,
            "spec_page": SPEC_PAGE,
            "spec_commit": SPEC_COMMIT,
            "body_loaded": False,
            "body_executed": False,
        },
        "nexus_authority": {
            "capabilities": list(nexus["capabilities"]),
            "required_tools": list(nexus["required_tools"]),
            "allowed_contexts": list(nexus["allowed_contexts"]),
            "verifier": nexus["verifier"],
        },
        "unrepresentable_fields": extra,
        "conflicts": conflicts,
        "notes": notes + list(UNREPRESENTED),
        "permissions_changed": False,
        "execution_authorized": False,
    }


def adapt_allowlisted_skills(project_root: Path) -> list[dict]:
    root = Path(project_root)
    views = []
    for skill_id, spec in SkillRegistry.CANONICAL.items():
        path = root / spec["relative_path"] / "SKILL.md"
        if not path.is_file():
            views.append({
                "skill_id": skill_id,
                "provenance": spec["relative_path"],
                "agent_skills": None,
                "nexus_authority": {
                    "capabilities": list(spec["capabilities"]),
                    "required_tools": list(spec["required_tools"]),
                    "allowed_contexts": list(spec["allowed_contexts"]),
                    "verifier": spec["verifier"],
                },
                "unrepresentable_fields": [],
                "conflicts": ["SKILL.md is absent"],
                "notes": ["no external skill was fetched"],
                "permissions_changed": False,
                "execution_authorized": False,
            })
            continue
        text = path.read_text(encoding="utf-8")
        views.append(adapt_skill(skill_id, spec, text))
    return views
