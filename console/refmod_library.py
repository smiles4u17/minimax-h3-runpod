"""RefMod upload validation and Prompt Book naming helpers."""
from __future__ import annotations

import json
import hashlib
import math
import re
import struct
from pathlib import Path
from typing import Any

REFMOD_PREFIX = "models/refmods"
ASSIGNMENTS_KEY = f"{REFMOD_PREFIX}/console_assignments.json"
CATALOG_KEY = f"{REFMOD_PREFIX}/console_catalog.json"
VALID_KINDS = {"image", "video", "audio", "bundle"}


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def embedded_metadata(path: Path) -> dict[str, Any]:
    """Read only the safetensors header; reject arbitrary weights."""
    with path.open("rb") as handle:
        size = path.stat().st_size
        raw = handle.read(8)
        if len(raw) != 8:
            raise ValueError("RefMod is not a safetensors file")
        length = struct.unpack("<Q", raw)[0]
        if length < 2 or length > min(size - 8, 16 * 1024 * 1024):
            raise ValueError("RefMod has an invalid safetensors header")
        header = json.loads(handle.read(length))
    outer = header.get("__metadata__") or {}
    encoded = outer.get("refmod_meta") or outer.get("audio_refmod_meta")
    if not isinstance(encoded, str):
        raise ValueError("The file has no embedded H3 RefMod metadata")
    meta = json.loads(encoded)
    if not isinstance(meta, dict) or meta.get("kind") not in VALID_KINDS:
        raise ValueError("The file is not a supported H3 RefMod")
    return meta


def refmod_label(name: str) -> str:
    filename = name.replace("\\", "/").rsplit("/", 1)[-1]
    stem = re.sub(r"\.safetensors$", "", filename, flags=re.I)
    return re.sub(r"^[0-9a-f]{64}__", "", stem)


def row_label(item: dict[str, Any]) -> str:
    chosen = str(item.get("label") or refmod_label(str(item["name"])))
    return re.sub(r"[^\w .-]", "", chosen, flags=re.UNICODE).strip()[:100] or refmod_label(str(item["name"]))


def clean_rows(rows: Any, library: set[str] | None = None) -> list[dict[str, Any]]:
    if not isinstance(rows, list) or len(rows) > 8:
        raise ValueError("A girl can have at most eight RefMods")
    result = []
    seen = set()
    for item in rows:
        if not isinstance(item, dict):
            raise ValueError("RefMod rows must be objects")
        name = str(item.get("name") or "").replace("\\", "/").strip()
        if (not name.lower().endswith(".safetensors") or name.startswith("/")
                or ".." in name.split("/") or re.match(r"^[A-Za-z]:", name)):
            raise ValueError("RefMod names must be relative .safetensors paths")
        if library is not None and name not in library:
            raise ValueError(f"RefMod is not on the server: {name}")
        if name in seen:
            continue
        seen.add(name)
        strength = float(item.get("strength", 1))
        raw_copies = item.get("copies", 1)
        copies = int(raw_copies)
        if str(raw_copies) not in {str(copies), f"{copies}.0"}:
            raise ValueError("RefMod copies must be a whole number")
        if not math.isfinite(strength) or not 0 <= strength <= 1 or not 1 <= copies <= 10:
            raise ValueError("RefMod strength must be 0–1 and copies 1–10")
        description = " ".join(str(item.get("description") or "").split())[:600]
        result.append({"name": name, "strength": strength, "copies": copies,
                       "enabled": item.get("enabled") is not False,
                       "description": description, "label": row_label(item)})
    return result


def active_rows(assignments: dict[str, Any], subject: str, subject_b: str = "") -> list[dict[str, Any]]:
    rows = list(assignments.get(subject) or [])
    if subject_b and subject_b != subject:
        rows.extend(assignments.get(subject_b) or [])
    active = []
    seen = set()
    for item in rows:
        if item.get("enabled") is False or float(item.get("strength", 1)) <= 0:
            continue
        if item["name"] in seen:
            continue
        seen.add(item["name"])
        active.append(dict(item))
    if len(active) > 8:
        raise ValueError("The selected girls have more than eight active RefMods combined")
    return active


def resolve_subject_assignments(assignments: dict[str, Any], *subjects: dict[str, Any] | None) -> dict[str, Any]:
    """Let all looks of a Prompt Book girl share her saved RefMods."""
    resolved = dict(assignments)
    for subject in subjects:
        if not subject:
            continue
        look_id = str(subject.get("id") or "")
        person_id = str(subject.get("person_id") or "")
        if look_id and person_id and look_id not in resolved and person_id in assignments:
            resolved[look_id] = assignments[person_id]
    return resolved


def prompt_with_refmods(prompt: str, assignments: dict[str, Any], subject: str, subject_b: str = "") -> str:
    result = prompt
    definitions = []
    for subject_tag, girl in (("<Subject 1>", subject), ("<Subject 5>", subject_b)):
        if not girl:
            continue
        rows = [item for item in assignments.get(girl) or [] if item.get("enabled") is not False and float(item.get("strength", 1)) > 0]
        if not rows:
            continue
        primary = row_label(rows[0])
        result = result.replace(subject_tag, f"<{primary}>")
        for item in rows:
            label = row_label(item)
            description = str(item.get("description") or "Saved H3 reference for this actress.").strip()
            definitions.append(f'"{label}": {description}')
        if len(rows) > 1:
            others = ", ".join(f'<{row_label(item)}>' for item in rows[1:])
            definitions.append(f"<{primary}> also uses {others} as identity references.")
    definitions = [line for line in definitions if line not in result]
    if definitions:
        marker = "subject_definitions:"
        if marker in result:
            result = result.replace(marker, marker + "\n" + "\n".join(definitions), 1)
        else:
            result = marker + "\n" + "\n".join(definitions) + "\n\n" + result
    return result
