"""Общие помощники тестов: путь к проекту и подготовленная БД."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import main  # noqa: E402
import seed as seed_module  # noqa: E402


def seeded_connection(db_path: Path):
    """Создать схему и загрузить операционный набор без записи data/."""
    conn = main.init_db(db_path, reset=True)
    main.seed_operational(conn, force=True, write_sources=False)
    return conn
