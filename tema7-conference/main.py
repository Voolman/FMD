#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Тема 7. Регистрация на научную конференцию.

Точка входа программы. Команды:
  python main.py init                 создать базу из schema.sql
  python main.py seed                 загрузить воспроизводимые данные
  python main.py import               импортировать CSV и JSON источники
  python main.py query N              выполнить операцию N из queries.sql
  python main.py demo                 показать несколько операций
  python main.py schedule [...]       включить принятый доклад в сеанс
                                      (--fail — демонстрация отката транзакции)
  python main.py export [--talk N]    экспортировать фрагмент в JSON
  python main.py graph                граф соавторства: путь, цикл, компоненты
  python main.py ontology             прямой вывод в модели понятий
  python main.py perf                 эксперимент с индексом (7 запусков)
  python main.py verify               запустить автоматические проверки
  python main.py all                  полный чистый запуск демонстрации
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import statistics
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "conference.db"
DATA_DIR = BASE_DIR / "data"
RESULTS_DIR = BASE_DIR / "results"
SCHEMA_PATH = BASE_DIR / "schema.sql"
QUERIES_PATH = BASE_DIR / "queries.sql"


# ---------------------------------------------------------------------------
# Подключение и инициализация
# ---------------------------------------------------------------------------
def connect(db_path: Path | str = DB_PATH) -> sqlite3.Connection:
    """Открывает базу с включёнными внешними ключами."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Создаёт схему с нуля (schema.sql содержит DROP и CREATE)."""
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()


def seed_db(conn: sqlite3.Connection, data_dir: Path | None = None) -> None:
    """Загружает воспроизводимые данные; при data_dir пересоздаёт источники."""
    from seed import SEED, seed_database, write_sources

    if data_dir is not None:
        write_sources(data_dir)
    seed_database(conn, random.Random(SEED))


def import_db(conn: sqlite3.Connection) -> dict:
    """Импортирует участников (CSV) и доклады (JSON)."""
    from import_data import import_sources

    return import_sources(conn, DATA_DIR, RESULTS_DIR)


# ---------------------------------------------------------------------------
# Выполнение операций из queries.sql
# ---------------------------------------------------------------------------
def parse_queries(path: Path) -> dict[int, str]:
    """Разбирает queries.sql на операции по маркерам «-- QN.»."""
    import re

    queries: dict[int, str] = {}
    current: int | None = None
    buffer: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"-- Q(\d+)\.", line)
        if match:
            if current is not None:
                queries[current] = "\n".join(buffer).strip()
            current = int(match.group(1))
            buffer = []
        elif current is not None:
            if line.strip().startswith("--") or not line.strip():
                continue
            buffer.append(line)
            if line.rstrip().endswith(";"):
                queries[current] = "\n".join(buffer).strip().rstrip(";")
                current = None
                buffer = []
    return queries


def default_params(conn: sqlite3.Connection, number: int) -> dict:
    """Подбирает параметры для операций изменения данных (Q11, Q12)."""
    if number == 11:
        row = conn.execute(
            """
            SELECT p.participant_id, s.session_id
            FROM participants p CROSS JOIN sessions s
            WHERE NOT EXISTS (
                SELECT 1 FROM registrations r
                WHERE r.participant_id = p.participant_id
                  AND r.session_id = s.session_id)
            ORDER BY p.participant_id, s.session_id
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            raise RuntimeError("нет свободной пары участник-сеанс для регистрации")
        return {
            "participant_id": row["participant_id"],
            "session_id": row["session_id"],
            "registered_at": "2026-03-01",
            "fee": 1000,
        }
    if number == 12:
        row = conn.execute(
            "SELECT registration_id FROM registrations WHERE status = 'registered'"
            " ORDER BY registration_id LIMIT 1"
        ).fetchone()
        if row is None:
            raise RuntimeError("нет регистраций в статусе registered")
        return {"registration_id": row["registration_id"]}
    return {}


def format_rows(rows) -> list[list[str]]:
    """Преобразует строки результата в текстовую матрицу (NULL явный)."""
    matrix = []
    for row in rows:
        matrix.append(["NULL" if value is None else str(value) for value in row])
    return matrix


def run_operation(conn: sqlite3.Connection, number: int, params: dict | None = None):
    """Выполняет операцию N и возвращает (заголовки, строки, число изменённых)."""
    queries = parse_queries(QUERIES_PATH)
    if number not in queries:
        raise KeyError(f"операция Q{number} не найдена")
    sql = queries[number]
    params = params if params is not None else default_params(conn, number)
    cur = conn.execute(sql, params)
    if cur.description is not None:
        headers = [d[0] for d in cur.description]
        rows = format_rows(cur.fetchall())
        return headers, rows, 0
    conn.commit()
    return [], [], cur.rowcount


def print_result(headers, rows, changed: int) -> None:
    """Печатает таблицу результата."""
    if not rows:
        print(f"(пустой результат)" + (f", изменено строк: {changed}" if changed else ""))
        return
    widths = [len(h) for h in headers]
    for row in rows:
        for i, value in enumerate(row):
            widths[i] = max(widths[i], len(value))
    line = "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers))
    print(line)
    print("  ".join("-" * w for w in widths))
    for row in rows:
        print("  ".join(value.ljust(widths[i]) for i, value in enumerate(row)))
    print(f"Строк: {len(rows)}")


# ---------------------------------------------------------------------------
# Предметная операция в транзакции
# ---------------------------------------------------------------------------
def schedule_talk(conn: sqlite3.Connection, talk_id: int, session_id: int,
                  slot_no: int, fail_after: bool = False) -> None:
    """Включает принятый доклад в сеанс одной транзакцией.

    Все проверки и два изменения (вставка в расписание и смена статуса
    доклада) выполняются атомарно. При fail_after=True после изменений
    возникает искусственная ошибка, и транзакция откатывается целиком.
    """
    with conn:  # commit при успехе, rollback при исключении
        talk = conn.execute(
            "SELECT status, section_id FROM talks WHERE talk_id = ?", (talk_id,)
        ).fetchone()
        if talk is None:
            raise ValueError(f"доклад {talk_id} не найден")
        if talk["status"] != "accepted":
            raise ValueError(
                f"доклад {talk_id} в статусе {talk['status']!r}: включить можно только accepted"
            )
        session = conn.execute(
            "SELECT section_id FROM sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        if session is None:
            raise ValueError(f"сеанс {session_id} не найден")
        if session["section_id"] != talk["section_id"]:
            raise ValueError("доклад и сеанс относятся к разным секциям")
        if conn.execute(
            "SELECT 1 FROM talk_schedule WHERE talk_id = ?", (talk_id,)
        ).fetchone():
            raise ValueError("доклад уже включён в расписание")
        if conn.execute(
            "SELECT 1 FROM talk_schedule WHERE session_id = ? AND slot_no = ?",
            (session_id, slot_no),
        ).fetchone():
            raise ValueError(f"слот {slot_no} в сеансе {session_id} уже занят")

        conn.execute(
            "INSERT INTO talk_schedule (talk_id, session_id, slot_no) VALUES (?, ?, ?)",
            (talk_id, session_id, slot_no),
        )
        conn.execute(
            "UPDATE talks SET status = 'scheduled' WHERE talk_id = ?", (talk_id,)
        )
        if fail_after:
            raise RuntimeError("искусственная ошибка после двух изменений")


def pick_schedulable(conn: sqlite3.Connection):
    """Ищет доклад и сеанс, которые можно связать без конфликтов."""
    return conn.execute(
        """
        SELECT t.talk_id, se.session_id,
               (SELECT COALESCE(MAX(slot_no), 0) + 1
                  FROM talk_schedule WHERE session_id = se.session_id) AS slot
        FROM talks t
        JOIN sessions se ON se.section_id = t.section_id
        WHERE t.status = 'accepted'
          AND NOT EXISTS (SELECT 1 FROM talk_schedule sch WHERE sch.talk_id = t.talk_id)
          AND (SELECT COUNT(*) FROM talk_schedule WHERE session_id = se.session_id) < 8
        ORDER BY t.talk_id, se.session_id
        LIMIT 1
        """
    ).fetchone()


def snapshot(conn: sqlite3.Connection, talk_id: int) -> dict:
    """Состояние, которое должно откатиться при ошибке транзакции."""
    status = conn.execute(
        "SELECT status FROM talks WHERE talk_id = ?", (talk_id,)
    ).fetchone()["status"]
    rows = conn.execute(
        "SELECT COUNT(*) FROM talk_schedule WHERE talk_id = ?", (talk_id,)
    ).fetchone()[0]
    return {"talk_status": status, "schedule_rows": rows,
            "schedule_total": conn.execute(
                "SELECT COUNT(*) FROM talk_schedule").fetchone()[0]}


# ---------------------------------------------------------------------------
# Экспорт фрагмента
# ---------------------------------------------------------------------------
def export_talk(conn: sqlite3.Connection, talk_id: int, out_path: Path) -> dict:
    """Экспортирует доклад с авторами и расписанием в JSON.

    Сохраняются типы (числа остаются числами, флаги — логическими),
    ссылки (идентификаторы) и пропуски (NULL → null).
    """
    talk = conn.execute(
        "SELECT talk_id, talk_code, title, status, submitted_at, section_id"
        " FROM talks WHERE talk_id = ?", (talk_id,)
    ).fetchone()
    if talk is None:
        raise ValueError(f"доклад {talk_id} не найден")
    section = conn.execute(
        "SELECT section_id, section_name FROM sections WHERE section_id = ?",
        (talk["section_id"],),
    ).fetchone()
    authors = []
    for row in conn.execute(
        """
        SELECT p.participant_id, p.full_name, p.email, ta.author_order, ta.is_presenter
        FROM talk_authors ta
        JOIN participants p ON p.participant_id = ta.participant_id
        WHERE ta.talk_id = ?
        ORDER BY ta.author_order
        """, (talk_id,)
    ):
        authors.append({
            "participant_id": row["participant_id"],
            "full_name": row["full_name"],
            "email": row["email"],
            "author_order": row["author_order"],
            "is_presenter": bool(row["is_presenter"]),
        })
    schedule = conn.execute(
        """
        SELECT sch.session_id, sch.slot_no, se.session_date, se.start_time, se.room
        FROM talk_schedule sch
        JOIN sessions se ON se.session_id = sch.session_id
        WHERE sch.talk_id = ?
        """, (talk_id,)
    ).fetchone()
    registrations_count = 0
    if schedule is not None:
        registrations_count = conn.execute(
            "SELECT COUNT(*) FROM registrations WHERE session_id = ?",
            (schedule["session_id"],),
        ).fetchone()[0]

    payload = {
        "talk": {
            "talk_id": talk["talk_id"],
            "code": talk["talk_code"],
            "title": talk["title"],
            "status": talk["status"],
            "submitted_at": talk["submitted_at"],
            "section": {"section_id": section["section_id"],
                        "name": section["section_name"]},
        },
        "authors": authors,
        "schedule": None if schedule is None else {
            "session_id": schedule["session_id"],
            "slot_no": schedule["slot_no"],
            "date": schedule["session_date"],
            "start_time": schedule["start_time"],
            "room": schedule["room"],
        },
        "registrations_count": registrations_count,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return payload


# ---------------------------------------------------------------------------
# Граф и модель понятий
# ---------------------------------------------------------------------------
def cmd_graph(conn: sqlite3.Connection) -> None:
    """Строит граф соавторства и демонстрирует алгоритмы."""
    from graph_extension import (build_graph, find_cycle, graph_summary,
                                 shortest_path)

    names = {
        row["participant_id"]: row["full_name"]
        for row in conn.execute("SELECT participant_id, full_name FROM participants")
    }
    edges = build_graph(conn)
    summary = graph_summary(conn, names)
    print(f"Вершин: {summary['vertices']}, рёбер: {summary['edges']} (всего рёбер в таблице: {edges})")
    print(f"Компонент связности: {len(summary['components'])}")
    if summary["path_example"]:
        ex = summary["path_example"]
        print(f"Путь: {ex['from']['name']} -> {ex['to']['name']}: {ex['path_ids']}")
    if summary["cycle"]:
        print(f"Найден цикл соавторства: {summary['cycle']}")
    else:
        print("В графе соавторства цикл не найден.")

    # Контрольный пример с циклом и недостижимой вершиной
    demo = {1: {2}, 2: {1, 3}, 3: {2, 1}, 4: set()}
    print("Контрольный пример: вершины 1-2-3 образуют цикл, вершина 4 изолирована.")
    print(f"  цикл: {find_cycle(demo)}")
    print(f"  путь 1 -> 4: {shortest_path(demo, 1, 4)} (недостижима)")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(RESULTS_DIR / "graph_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)


def cmd_ontology() -> None:
    """Применяет правила модели понятий до неподвижной точки."""
    from graph_extension import apply_rules, load_ontology

    spec = load_ontology(DATA_DIR / "ontology.json")
    result = apply_rules(spec["triples"], spec["rules"])
    print(f"Классов: {len(spec['classes'])}, свойств: {len(spec['properties'])}, "
          f"экземпляров: {sum(len(v) for v in spec['instances'].values())}")
    print(f"Исходных троек: {len(spec['triples'])}")
    print("Выведенные факты:")
    for fact, rule in result["derived"]:
        print(f"  {rule}: ({', '.join(fact)})")
    print(f"Всего фактов после замыкания: {len(result['facts'])}")
    print("Отсутствие факта не считается его отрицанием (открытый мир).")
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(RESULTS_DIR / "ontology_derivation.json", "w", encoding="utf-8") as f:
        json.dump(
            {
                "source_triples": len(spec["triples"]),
                "derived": [{"rule": rule, "fact": list(fact)}
                            for fact, rule in result["derived"]],
                "all_facts": sorted(list(fact) for fact in result["facts"]),
            },
            f, ensure_ascii=False, indent=2,
        )


# ---------------------------------------------------------------------------
# Эксперимент с индексом
# ---------------------------------------------------------------------------
def perf_index(runs: int = 7, warmup: int = 2) -> None:
    """Сравнивает план и медианное время запроса до и после создания индекса.

    В отдельной базе генерируется 50 000 регистраций; измеряется один и тот же
    агрегирующий запрос. Результаты сохраняются в results/.
    """
    rng = random.Random(2026)
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE sessions (
            session_id INTEGER PRIMARY KEY,
            section_id INTEGER NOT NULL,
            session_date TEXT NOT NULL,
            room TEXT NOT NULL,
            capacity INTEGER NOT NULL
        );
        CREATE TABLE registrations (
            registration_id INTEGER PRIMARY KEY,
            participant_id INTEGER NOT NULL,
            session_id INTEGER NOT NULL,
            fee NUMERIC NOT NULL,
            UNIQUE (participant_id, session_id)
        );
        """
    )
    dates = [f"2026-03-{13 + i:02d}" for i in range(10)]
    sessions = []
    for sid in range(1, 301):
        sessions.append((sid, (sid - 1) % 6 + 1, dates[(sid - 1) % 10],
                         f"А-{100 + sid % 5}", 30 + (sid % 7) * 10))
    conn.executemany("INSERT INTO sessions VALUES (?, ?, ?, ?, ?)", sessions)

    registrations = []
    rid = 0
    for pid in range(1, 501):
        for sid in rng.sample(range(1, 301), 100):
            rid += 1
            registrations.append((rid, pid, sid, rng.choice([0, 500, 1000, 1500, 2500])))
    conn.executemany("INSERT INTO registrations VALUES (?, ?, ?, ?)", registrations)
    conn.commit()

    query = """
        SELECT COUNT(*) AS registrations, SUM(fee) AS total_fee
        FROM registrations
        WHERE session_id = ?
    """
    params = (150,)

    def explain() -> str:
        rows = conn.execute("EXPLAIN QUERY PLAN " + query, params).fetchall()
        return "\n".join(" | ".join(str(v) for v in row[1:]) for row in rows)

    def measure() -> tuple[float, list[float], list]:
        for _ in range(warmup):
            conn.execute(query, params).fetchall()
        times, rows = [], None
        for _ in range(runs):
            started = time.perf_counter()
            rows = conn.execute(query, params).fetchall()
            times.append(time.perf_counter() - started)
        return statistics.median(times), times, rows

    plan_before = explain()
    median_before, times_before, rows_before = measure()

    conn.execute("CREATE INDEX idx_registrations_session ON registrations (session_id)")
    conn.commit()

    plan_after = explain()
    median_after, times_after, rows_after = measure()

    assert rows_before == rows_after, "результаты запроса до и после индекса различаются"

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "explain_before.txt").write_text(
        f"Запрос:\n{query.strip()}\n\nПлан ДО индекса:\n{plan_before}\n", encoding="utf-8")
    (RESULTS_DIR / "explain_after.txt").write_text(
        f"Индекс: CREATE INDEX idx_registrations_session ON registrations (session_id)\n\n"
        f"План ПОСЛЕ индекса:\n{plan_after}\n", encoding="utf-8")
    lines = [
        "Эксперимент с индексом (50 000 регистраций, 300 сеансов)",
        f"Запрос: сводка регистраций по одному сеансу (session_id = {params[0]})",
        "",
        "ДО индекса:",
        "  план: " + plan_before.replace("\n", " / "),
        "  времена, с: " + ", ".join(f"{t:.4f}" for t in times_before),
        f"  медиана: {median_before * 1000:.2f} мс",
        "",
        "ПОСЛЕ индекса idx_registrations_session(session_id):",
        "  план: " + plan_after.replace("\n", " / "),
        "  времена, с: " + ", ".join(f"{t:.4f}" for t in times_after),
        f"  медиана: {median_after * 1000:.2f} мс",
        "",
        f"Ускорение по медиане: {median_before / median_after:.1f}x",
        f"Результаты запроса совпали: {rows_before == rows_after}",
    ]
    (RESULTS_DIR / "index_timings.txt").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


# ---------------------------------------------------------------------------
# Команды
# ---------------------------------------------------------------------------
def cmd_demo(conn: sqlite3.Connection) -> None:
    """Показывает несколько операций из набора."""
    for number in (1, 5, 6, 9):
        headers, rows, changed = run_operation(conn, number)
        print(f"\n=== Операция Q{number} ===")
        print_result(headers, rows, changed)


def cmd_schedule(conn: sqlite3.Connection, args) -> None:
    """Выполняет предметную операцию; при --fail показывает откат."""
    if args.talk and args.session and args.slot:
        talk_id, session_id, slot = args.talk, args.session, args.slot
    else:
        picked = pick_schedulable(conn)
        if picked is None:
            print("Нет доклада и сеанса, которые можно связать.")
            return
        talk_id, session_id, slot = picked
    print(f"Доклад {talk_id}, сеанс {session_id}, слот {slot}")
    before = snapshot(conn, talk_id)
    print(f"До операции: {before}")
    if args.fail:
        try:
            schedule_talk(conn, talk_id, session_id, slot, fail_after=True)
        except RuntimeError as error:
            after = snapshot(conn, talk_id)
            print(f"Искусственная ошибка: {error}")
            print(f"После отката: {after}")
            rolled_back = before == after
            print(f"Полный откат подтверждён: {rolled_back}")
        except ValueError as error:
            print(f"Операция невозможна: {error}")
        return
    try:
        schedule_talk(conn, talk_id, session_id, slot)
    except ValueError as error:
        print(f"Операция невозможна: {error}")
        return
    after = snapshot(conn, talk_id)
    print(f"После операции: {after}")


def cmd_export(conn: sqlite3.Connection, args) -> None:
    talk_id = args.talk
    if talk_id is None:
        row = conn.execute(
            "SELECT talk_id FROM talk_schedule ORDER BY talk_id LIMIT 1"
        ).fetchone()
        talk_id = row[0] if row else 1
    out = Path(args.out) if args.out else RESULTS_DIR / "export_example.json"
    payload = export_talk(conn, talk_id, out)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"\nСохранено: {out}")


def cmd_verify() -> None:
    """Запускает набор автоматических проверок (unittest)."""
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
        cwd=BASE_DIR,
    )
    sys.exit(result.returncode)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Тема 7. Регистрация на научную конференцию")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="создать базу из schema.sql")
    sub.add_parser("seed", help="загрузить воспроизводимые данные")
    sub.add_parser("import", help="импортировать CSV и JSON")
    query = sub.add_parser("query", help="выполнить операцию N из queries.sql")
    query.add_argument("number", type=int)
    sub.add_parser("demo", help="показать несколько операций")
    schedule = sub.add_parser("schedule", help="включить доклад в сеанс")
    schedule.add_argument("--talk", type=int)
    schedule.add_argument("--session", type=int)
    schedule.add_argument("--slot", type=int)
    schedule.add_argument("--fail", action="store_true",
                          help="искусственная ошибка для демонстрации отката")
    export = sub.add_parser("export", help="экспорт фрагмента в JSON")
    export.add_argument("--talk", type=int)
    export.add_argument("--out")
    sub.add_parser("graph", help="граф соавторства")
    sub.add_parser("ontology", help="вывод в модели понятий")
    sub.add_parser("perf", help="эксперимент с индексом")
    sub.add_parser("verify", help="автоматические проверки")
    sub.add_parser("all", help="полный чистый запуск")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    if args.command == "verify":
        cmd_verify()
        return
    if args.command == "perf":
        perf_index()
        return
    if args.command == "ontology":
        cmd_ontology()
        return

    conn = connect()
    try:
        if args.command == "init":
            init_db(conn)
            print("База создана по schema.sql.")
        elif args.command == "seed":
            seed_db(conn, DATA_DIR)
            print("Данные загружены (SEED = 2026).")
        elif args.command == "import":
            stats = import_db(conn)
            print("Импорт завершён:")
            for source, values in stats.items():
                print(f"  {source}: {values}")
        elif args.command == "query":
            headers, rows, changed = run_operation(conn, args.number)
            if headers:
                print_result(headers, rows, changed)
            else:
                print(f"Операция Q{args.number} выполнена, изменено строк: {changed}")
        elif args.command == "demo":
            cmd_demo(conn)
        elif args.command == "schedule":
            cmd_schedule(conn, args)
        elif args.command == "export":
            cmd_export(conn, args)
        elif args.command == "graph":
            cmd_graph(conn)
        elif args.command == "all":
            init_db(conn)
            seed_db(conn, DATA_DIR)
            stats = import_db(conn)
            print("Импорт:", stats)
            cmd_graph(conn)
            cmd_demo(conn)
            print("\nПолный запуск завершён.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
