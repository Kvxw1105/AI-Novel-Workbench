from __future__ import annotations

import sys
from pathlib import Path

import pytest


API_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_ROOT / "src"))


@pytest.fixture
def repository(tmp_path: Path):
    from novel_workbench.repository import NovelRepository

    return NovelRepository(tmp_path / "workbench.db")

