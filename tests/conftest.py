from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.util import read_json, write_json  # noqa: E402


@pytest.fixture
def demo_root(tmp_path: Path) -> Path:
    """A writable copy of the fictional demo data root."""
    dest = tmp_path / "data"
    shutil.copytree(ROOT / "fixtures" / "demo" / "data", dest)
    return dest


def apply_later(root: Path) -> None:
    """Overlay the step-5 price change and step-6 new annual report."""
    later = ROOT / "fixtures" / "demo" / "later"
    for src in later.rglob("*.json"):
        rel = src.relative_to(later)
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)


def load(path: Path):
    return read_json(path)


def save(path: Path, data) -> None:
    write_json(path, data)
