# -*- coding: utf-8 -*-
"""Автоматические проверки проекта «Регистрация на научную конференцию».

Запуск: python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import random
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR))

from graph_extension import apply_rules, find_cycle, load_ontology, shortest_path  # noqa: E402
from import_data import import_sources  # noqa: E402
from main import (connect, export_talk, init_db, parse_queries, run_operation,  # noqa: E402
                  schedule_talk, seed_db)

SCHEMA = BASE_DIR / "schema.sql"
FIXTURE = Path(__file__).resolve().parent / "small_fixture.sql"
DATA_DIR = BASE_DIR / "data"


class ConferenceTestCase(unittest.TestCase):
    """Общая настройка: временная база по схеме и малому набору данных."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.conn = connect(self.tmp_path / "test.db")
        self.conn.executescript(SCHEMA.read_text(encoding="utf-8"))
        self.conn.executescript(FIXTURE.read_text(encoding="utf-8"))
        self.conn.commit()

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp.cleanup()

    # 1. Дубликат ключа -------------------------------------------------------
    def test_duplicate_email_rejected(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO participants (full_name, email, org_id, role, registered_at)"
                " VALUES (?, ?, ?, ?, ?)",
                ("Дубль Дубль Дубль", "ivanov@example.ru", 1, "author", "2026-02-01"),
            )

    # 2. Неверная ссылка ------------------------------------------------------
    def test_foreign_key_rejected(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO participants (full_name, email, org_id, role, registered_at)"
                " VALUES (?, ?, ?, ?, ?)",
                ("Без Организации", "noorg@example.ru", 999, "author", "2026-02-01"),
            )

    # 3. Недопустимое значение ----------------------------------------------
    def test_invalid_role_rejected(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO participants (full_name, email, org_id, role, registered_at)"
                " VALUES (?, ?, ?, ?, ?)",
                ("Неверная Роль", "badrole@example.ru", 1, "speaker", "2026-02-01"),
            )

    # 4. Пустой результат запроса -------------------------------------------
    def test_empty_query_result_is_handled(self) -> None:
        headers, rows, _ = run_operation(self.conn, 4)  # расписание пусто
        self.assertIn("talk_code", headers)
        self.assertEqual(rows, [])

    # 5. Откат транзакции -----------------------------------------------------
    def test_transaction_rollback_on_artificial_error(self) -> None:
        before = (
            self.conn.execute("SELECT status FROM talks WHERE talk_id = 1").fetchone()[0],
            self.conn.execute("SELECT COUNT(*) FROM talk_schedule").fetchone()[0],
        )
        with self.assertRaises(RuntimeError):
            schedule_talk(self.conn, 1, 1, 1, fail_after=True)
        after = (
            self.conn.execute("SELECT status FROM talks WHERE talk_id = 1").fetchone()[0],
            self.conn.execute("SELECT COUNT(*) FROM talk_schedule").fetchone()[0],
        )
        self.assertEqual(before, after, "откат должен вернуть оба изменения")

    # 6. Успешная операция и конфликт слотов ---------------------------------
    def test_schedule_success_and_slot_conflict(self) -> None:
        schedule_talk(self.conn, 1, 1, 1)
        status = self.conn.execute("SELECT status FROM talks WHERE talk_id = 1").fetchone()[0]
        self.assertEqual(status, "scheduled")
        with self.assertRaises(ValueError):
            schedule_talk(self.conn, 3, 1, 1)  # слот 1 уже занят
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM talk_schedule").fetchone()[0], 1)

    # 7. Повторная загрузка ----------------------------------------------------
    def test_reimport_is_idempotent(self) -> None:
        db2 = self.tmp_path / "seed.db"
        conn2 = connect(db2)
        try:
            init_db(conn2)
            seed_db(conn2)
            results = self.tmp_path / "results"
            first = import_sources(conn2, DATA_DIR, results)
            counts_first = self._counts(conn2)
            second = import_sources(conn2, DATA_DIR, results)
            counts_second = self._counts(conn2)
        finally:
            conn2.close()
        self.assertEqual(counts_first, counts_second, "повторный импорт не должен менять счётчики")
        self.assertEqual(first["participants.csv"]["errors"], second["participants.csv"]["errors"])
        self.assertTrue((results / "import_errors.log").exists())

    @staticmethod
    def _counts(conn: sqlite3.Connection) -> dict:
        tables = ["organizations", "participants", "talks", "talk_authors"]
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}

    # 8. Экспорт и обратное чтение ---------------------------------------------
    def test_export_and_read_back(self) -> None:
        schedule_talk(self.conn, 1, 1, 1)
        out = self.tmp_path / "export.json"
        export_talk(self.conn, 1, out)
        with open(out, encoding="utf-8") as f:
            payload = json.load(f)
        self.assertIsInstance(payload["talk"]["talk_id"], int)
        self.assertIsInstance(payload["authors"][0]["is_presenter"], bool)
        self.assertIsInstance(payload["schedule"]["session_id"], int)
        self.assertEqual(payload["schedule"]["session_id"], 1)
        self.assertEqual(payload["registrations_count"], 1)
        self.assertEqual(len(payload["authors"]), 2)

        export_talk(self.conn, 2, out)  # доклад без расписания
        with open(out, encoding="utf-8") as f:
            payload2 = json.load(f)
        self.assertIsNone(payload2["schedule"], "пропуск сохраняется как null")

    # 9. Корректность графового расширения -------------------------------------
    def test_graph_reachability_and_cycle(self) -> None:
        adj = {1: {2}, 2: {1, 3}, 3: {2, 1}, 4: set()}
        self.assertEqual(shortest_path(adj, 1, 3), [1, 2, 3])
        self.assertIsNone(shortest_path(adj, 1, 4), "вершина 4 недостижима")
        cycle = find_cycle(adj)
        self.assertIsNotNone(cycle)
        self.assertEqual(cycle[0], cycle[-1], "цикл должен быть замкнут")
        self.assertEqual(set(cycle), {1, 2, 3})
        self.assertIsNone(find_cycle({1: {2}, 2: {1}}))

    # 10. Корректность модели понятий ------------------------------------------
    def test_ontology_forward_chaining(self) -> None:
        spec = load_ontology(DATA_DIR / "ontology.json")
        result = apply_rules(spec["triples"], spec["rules"])
        derived = {fact for fact, _rule in result["derived"]}
        self.assertIn(("участникВСекции", "Анна Смирнова", "Секция 1: Базы данных"), derived)
        self.assertIn(("организацияВСекции", "МГТУ", "Секция 1: Базы данных"), derived)
        self.assertEqual(len(derived), 4)
        again = apply_rules(sorted(result["facts"]), spec["rules"])
        self.assertEqual(again["derived"], [], "замыкание должно быть неподвижной точкой")

    # 12. Отказ при неверном статусе или секции -------------------------------
    def test_schedule_rejects_wrong_status_and_section(self) -> None:
        with self.assertRaises(ValueError):
            schedule_talk(self.conn, 2, 2, 1)  # доклад 2 ещё не принят
        with self.assertRaises(ValueError):
            schedule_talk(self.conn, 1, 2, 1)  # сеанс 2 из другой секции
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM talk_schedule").fetchone()[0], 0)

    # 11. Полнота набора операций ---------------------------------------------
    def test_query_catalog_has_12_operations(self) -> None:
        numbers = sorted(parse_queries(BASE_DIR / "queries.sql"))
        self.assertEqual(numbers, list(range(1, 13)))


if __name__ == "__main__":
    unittest.main()
