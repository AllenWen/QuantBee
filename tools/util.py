"""Shared, dependency-free helpers: time, JSON, digests and deep comparisons."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

IMMUTABLE_RECORD_DIRS = (
    "research/",
    "evidence/sources/",
    "evidence/facts/",
    "evidence/disabled/",
    "tasks/claims/",
    "tasks/releases/",
    "tasks/deliveries/",
    "tasks/issues/",
    "universe/companies/",
    "universe/securities/",
    "fundamentals/",
    "market/",
)


def read_json(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: Path, data: Any, *, sort_keys: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=sort_keys) + "\n"
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def canonical_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_json(data: Any) -> str:
    return sha256_text(canonical_json(data))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def iter_json_files(directory: Path) -> list[Path]:
    if not directory.exists():
        return []
    return sorted(p for p in directory.rglob("*.json") if p.is_file() and not any(part.startswith(".") for part in p.parts))


def parse_dt(value: Any) -> datetime:
    """Parse an ISO-8601 timestamp; naive values are treated as UTC."""
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def try_parse_dt(value: Any) -> datetime | None:
    try:
        return parse_dt(value)
    except (ValueError, TypeError):
        return None


def parse_date(value: Any) -> date:
    if not isinstance(value, str):
        raise ValueError("date must be a string")
    return date.fromisoformat(value[:10])


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def slug(value: str, max_len: int = 48) -> str:
    out = re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")
    return (out or "x")[:max_len]


def deep_diff(expected: Any, actual: Any, path: str = "$", tol: float = 1e-6) -> list[str]:
    """Return JSON paths where two documents differ (numeric tolerance for floats)."""
    diffs: list[str] = []
    if isinstance(expected, bool) or isinstance(actual, bool):
        if expected is not actual:
            diffs.append(f"{path}: {expected!r} != {actual!r}")
        return diffs
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        if not (math.isfinite(float(expected)) and math.isfinite(float(actual))) or abs(float(expected) - float(actual)) > tol * max(1.0, abs(float(expected))):
            diffs.append(f"{path}: {expected!r} != {actual!r}")
        return diffs
    if type(expected) is not type(actual):
        diffs.append(f"{path}: type {type(expected).__name__} != {type(actual).__name__}")
        return diffs
    if isinstance(expected, dict):
        for key in sorted(set(expected) | set(actual)):
            if key not in expected:
                diffs.append(f"{path}.{key}: unexpected")
            elif key not in actual:
                diffs.append(f"{path}.{key}: missing")
            else:
                diffs.extend(deep_diff(expected[key], actual[key], f"{path}.{key}", tol))
        return diffs
    if isinstance(expected, list):
        if len(expected) != len(actual):
            diffs.append(f"{path}: length {len(expected)} != {len(actual)}")
            return diffs
        for i, (a, b) in enumerate(zip(expected, actual)):
            diffs.extend(deep_diff(a, b, f"{path}[{i}]", tol))
        return diffs
    if expected != actual:
        diffs.append(f"{path}: {expected!r} != {actual!r}")
    return diffs


def keys_present(data: Any, forbidden_keys: Iterable[str]) -> list[str]:
    """Recursively find forbidden keys (case-insensitive exact match)."""
    forbidden = {k.lower() for k in forbidden_keys}
    found: list[str] = []

    def walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if str(key).lower() in forbidden:
                    found.append(f"{path}.{key}" if path else str(key))
                walk(value, f"{path}.{key}" if path else str(key))
        elif isinstance(node, list):
            for idx, value in enumerate(node):
                walk(value, f"{path}[{idx}]")

    walk(data, "")
    return found
