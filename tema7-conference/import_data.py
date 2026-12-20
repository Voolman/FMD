# -*- coding: utf-8 -*-
"""Импорт двух локальных источников с различающимися схемами.

Источники:
  * data/participants.csv  — текстовый CSV с разделителем «;»
  * data/talks.json        — JSON-массив докладов

Импорт идемпотентен: повторный запуск не создаёт дублей, а обновляет
существующие записи по естественным ключам (email участника, код доклада).
Ошибочные строки не прерывают импорт, а попадают в журнал ошибок
(таблица import_log и файл results/import_errors.log).
"""
from __future__ import annotations

import csv
import json
import re
from datetime import datetime
from pathlib import Path

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ROLES = {"author", "listener", "organizer"}
STATUSES = {"submitted", "accepted", "rejected", "scheduled"}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _log(conn, source: str, row_ref: str, message: str) -> None:
    """Записывает ошибку строки в журнал импорта."""
    conn.execute(
        "INSERT INTO import_log (source, row_ref, message, created_at) VALUES (?, ?, ?, ?)",
        (source, row_ref, message, _now()),
    )


def _get_or_create_org(conn, name: str, country: str) -> int:
    """Сопоставляет название организации из источника с идентификатором."""
    row = conn.execute(
        "SELECT org_id FROM organizations WHERE org_name = ?", (name,)
    ).fetchone()
    if row:
        return row[0]
    cur = conn.execute(
        "INSERT INTO organizations (org_name, country) VALUES (?, ?)", (name, country)
    )
    return cur.lastrowid


def import_participants_csv(conn, path: Path) -> dict:
    """Импорт участников из CSV. Ключ сопоставления — email."""
    stats = {"inserted": 0, "updated": 0, "errors": 0}
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=";")
        required = {"ФИО", "email", "организация", "роль", "дата_регистрации"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f"В CSV нет обязательных колонок: {required}")
        for line_no, row in enumerate(reader, start=2):
            ref = f"строка {line_no}"
            full_name = (row.get("ФИО") or "").strip()
            email = (row.get("email") or "").strip().lower()
            org_name = (row.get("организация") or "").strip()
            country = (row.get("страна") or "Россия").strip()
            role = (row.get("роль") or "").strip()
            reg_date = (row.get("дата_регистрации") or "").strip()

            if not full_name or not org_name or not reg_date:
                _log(conn, "participants.csv", ref, "пустое обязательное поле")
                stats["errors"] += 1
                continue
            if not EMAIL_RE.match(email):
                _log(conn, "participants.csv", ref, f"некорректный email: {email!r}")
                stats["errors"] += 1
                continue
            if role not in ROLES:
                _log(conn, "participants.csv", ref, f"недопустимая роль: {role!r}")
                stats["errors"] += 1
                continue

            org_id = _get_or_create_org(conn, org_name, country)
            existing = conn.execute(
                "SELECT participant_id FROM participants WHERE email = ?", (email,)
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE participants SET full_name = ?, org_id = ?, role = ?"
                    " WHERE participant_id = ?",
                    (full_name, org_id, role, existing[0]),
                )
                stats["updated"] += 1
            else:
                conn.execute(
                    "INSERT INTO participants (full_name, email, org_id, role, registered_at)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (full_name, email, org_id, role, reg_date),
                )
                stats["inserted"] += 1
    return stats


def import_talks_json(conn, path: Path) -> dict:
    """Импорт докладов из JSON. Ключ сопоставления — код доклада."""
    stats = {"inserted": 0, "updated": 0, "errors": 0}
    with open(path, encoding="utf-8") as f:
        items = json.load(f)
    for idx, item in enumerate(items, start=1):
        ref = f"элемент {idx} ({item.get('code', '?')})"
        code = (item.get("code") or "").strip()
        title = (item.get("title") or "").strip()
        section_name = (item.get("section") or "").strip()
        status = (item.get("status") or "").strip()
        submitted = (item.get("submitted_at") or "").strip()
        author_emails = item.get("authors") or []

        if not code or not title or not submitted:
            _log(conn, "talks.json", ref, "пустое обязательное поле")
            stats["errors"] += 1
            continue
        if status not in STATUSES:
            _log(conn, "talks.json", ref, f"недопустимый статус: {status!r}")
            stats["errors"] += 1
            continue
        section = conn.execute(
            "SELECT section_id FROM sections WHERE section_name = ?", (section_name,)
        ).fetchone()
        if not section:
            _log(conn, "talks.json", ref, f"неизвестная секция: {section_name!r}")
            stats["errors"] += 1
            continue
        author_ids = []
        missing = []
        for email in author_emails:
            row = conn.execute(
                "SELECT participant_id FROM participants WHERE email = ?",
                (email.strip().lower(),),
            ).fetchone()
            if row:
                author_ids.append(row[0])
            else:
                missing.append(email)
        if not author_ids or missing:
            _log(conn, "talks.json", ref,
                 f"не найдены авторы: {', '.join(map(str, missing)) or 'список пуст'}")
            stats["errors"] += 1
            continue

        existing = conn.execute(
            "SELECT talk_id, status, section_id FROM talks WHERE talk_code = ?", (code,)
        ).fetchone()
        presenter_id = author_ids[0]
        if existing:
            talk_id, current_status, current_section = existing
            new_status = status
            in_schedule = conn.execute(
                "SELECT 1 FROM talk_schedule WHERE talk_id = ?", (talk_id,)
            ).fetchone() is not None
            if in_schedule and status != "scheduled":
                _log(conn, "talks.json", ref,
                     f"статус {status!r} не применён: доклад включён в расписание")
                new_status = "scheduled"
            new_section = section[0]
            if in_schedule and section[0] != current_section:
                _log(conn, "talks.json", ref,
                     "секция не изменена: доклад включён в расписание другого сеанса")
                new_section = current_section
            old_presenter = conn.execute(
                "SELECT participant_id FROM talk_authors"
                " WHERE talk_id = ? AND is_presenter = 1", (talk_id,)
            ).fetchone()
            if old_presenter and old_presenter[0] in author_ids:
                presenter_id = old_presenter[0]
            conn.execute(
                "UPDATE talks SET title = ?, section_id = ?, status = ?, submitted_at = ?"
                " WHERE talk_id = ?",
                (title, new_section, new_status, submitted, talk_id),
            )
            conn.execute("DELETE FROM talk_authors WHERE talk_id = ?", (talk_id,))
            stats["updated"] += 1
        else:
            cur = conn.execute(
                "INSERT INTO talks (talk_code, title, section_id, status, submitted_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (code, title, section[0], status, submitted),
            )
            talk_id = cur.lastrowid
            stats["inserted"] += 1
        for order, pid in enumerate(author_ids, start=1):
            conn.execute(
                "INSERT INTO talk_authors (talk_id, participant_id, author_order, is_presenter)"
                " VALUES (?, ?, ?, ?)",
                (talk_id, pid, order, 1 if pid == presenter_id else 0),
            )
    return stats


def write_error_log(conn, path: Path) -> None:
    """Выгружает журнал ошибок последнего импорта в текстовый файл."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = conn.execute(
        "SELECT source, row_ref, message, created_at FROM import_log ORDER BY log_id"
    ).fetchall()
    with open(path, "w", encoding="utf-8") as f:
        if not rows:
            f.write("Ошибок импорта нет.\n")
        for source, ref, message, created in rows:
            f.write(f"[{created}] {source}, {ref}: {message}\n")


def import_sources(conn, data_dir: Path, results_dir: Path) -> dict:
    """Полный импорт: очистка журнала, CSV, JSON, выгрузка журнала ошибок."""
    conn.execute("DELETE FROM import_log")
    stats = {
        "participants.csv": import_participants_csv(conn, data_dir / "participants.csv"),
        "talks.json": import_talks_json(conn, data_dir / "talks.json"),
    }
    conn.commit()
    write_error_log(conn, results_dir / "import_errors.log")
    return stats
