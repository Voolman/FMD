# -*- coding: utf-8 -*-
"""Генерация воспроизводимых синтетических данных для конференции.

Фиксированный параметр генерации: SEED = 2026.
Данные синтетические, персональные сведения вымышлены.
"""
from __future__ import annotations

import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 2026

SURNAMES = [
    "Смирнов", "Кузнецов", "Попов", "Соколов", "Лебедев", "Козлов",
    "Новиков", "Морозов", "Волков", "Соловьёв", "Васильев", "Зайцев",
    "Павлов", "Семёнов", "Голубев", "Виноградов", "Богданов", "Воробьёв",
    "Фёдоров", "Михайлов", "Беляев", "Тарасов", "Белов", "Комаров",
    "Орлов", "Киселёв", "Макаров", "Андреев", "Ковалёв", "Ильин",
]
FIRST_NAMES_M = ["Александр", "Дмитрий", "Иван", "Максим", "Артём", "Сергей", "Андрей", "Михаил"]
FIRST_NAMES_F = ["Анна", "Мария", "Елена", "Ольга", "Татьяна", "Ирина", "Светлана", "Юлия"]
PATRONYMIC_M = ["Александрович", "Дмитриевич", "Иванович", "Сергеевич", "Андреевич"]
PATRONYMIC_F = ["Александровна", "Дмитриевна", "Ивановна", "Сергеевна", "Андреевна"]

ORGS = [
    ("Московский технический университет", "Россия", "Москва"),
    ("Санкт-Петербургский политехнический институт", "Россия", "Санкт-Петербург"),
    ("Институт системного анализа", "Россия", "Москва"),
    ("Казанский федеральный университет", "Россия", "Казань"),
    ("Новосибирский исследовательский центр", "Россия", "Новосибирск"),
    ("ООО «Аналитические технологии»", "Россия", "Москва"),
    ("Уральский институт информатики", "Россия", "Екатеринбург"),
    ("Южный научный центр", "Россия", "Ростов-на-Дону"),
]

SECTIONS = [
    "Базы данных и анализ данных",
    "Машинное обучение",
    "Информационная безопасность",
    "Программная инженерия",
    "Алгоритмы и структуры данных",
    "Компьютерные сети",
]

ROOMS = ["А-101", "А-102", "Б-201", "Б-202", "В-301"]
CAPACITIES = [30, 40, 50, 60, 80, 100, 120]
SLOTS = ["10:00", "13:00", "16:00"]
DATES = [date(2026, 3, 13) + timedelta(days=i) for i in range(3)]

TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "",
    "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


def translit(text: str) -> str:
    """Транслитерация русского текста латиницей (для e-mail и имён файлов)."""
    return "".join(TRANSLIT.get(ch.lower(), ch) for ch in text)


def _names(rng: random.Random, count: int) -> list[str]:
    """Уникальные ФИО из детерминированного перемешивания списков."""
    result: list[str] = []
    seen: set[str] = set()
    while len(result) < count:
        surname = rng.choice(SURNAMES)
        if rng.random() < 0.5:
            first, patron = rng.choice(FIRST_NAMES_M), rng.choice(PATRONYMIC_M)
        else:
            first, patron = rng.choice(FIRST_NAMES_F), rng.choice(PATRONYMIC_F)
        full = f"{surname} {first} {patron}"
        if full not in seen:
            seen.add(full)
            result.append(full)
    return result


def _talk_titles(section: str, n: int) -> list[str]:
    """Правдоподобные названия докладов для секции."""
    templates = [
        "Методы {0} в задачах обработки данных",
        "Сравнительный анализ подходов к {0}",
        "Практический опыт применения {0}",
        "Ограничения существующих решений в области {0}",
        "Инструментальная поддержка {0}",
    ]
    topics = {
        SECTIONS[0]: ["нормализации схем", "оптимизации запросов", "аналитических витрин"],
        SECTIONS[1]: ["классификации текстов", "обучения без учителя", "интерпретации моделей"],
        SECTIONS[2]: ["контроля доступа", "анализа уязвимостей", "защиты персональных данных"],
        SECTIONS[3]: ["автоматического тестирования", "рефакторинга кода", "метрик качества"],
        SECTIONS[4]: ["графовых алгоритмов", "динамического программирования", "структур данных"],
        SECTIONS[5]: ["маршрутизации", "мониторинга сетей", "отказоустойчивости"],
    }
    result = []
    for i in range(n):
        topic = topics[section][i % len(topics[section])]
        tpl = templates[i % len(templates)]
        result.append(tpl.format(topic))
    return result


def seed_database(conn, rng: random.Random | None = None) -> None:
    """Заполняет операционную базу воспроизводимыми данными."""
    rng = rng or random.Random(SEED)
    cur = conn.cursor()

    # --- Организации --------------------------------------------------------
    for org_id, (name, country, city) in enumerate(ORGS, start=1):
        cur.execute(
            "INSERT INTO organizations (org_id, org_name, country, city) VALUES (?, ?, ?, ?)",
            (org_id, name, country, city),
        )

    # --- Участники ----------------------------------------------------------
    names = _names(rng, 30)
    participants = []
    for i, full_name in enumerate(names, start=1):
        surname = full_name.split()[0]
        email = f"{translit(surname)}.{i:02d}@example.ru"
        role = rng.choices(["author", "listener", "organizer"], weights=[6, 3, 1])[0]
        org_id = rng.randint(1, len(ORGS))
        reg_date = date(2026, 1, 10) + timedelta(days=rng.randint(0, 60))
        participants.append((i, full_name, email, org_id, role, reg_date.isoformat()))
    cur.executemany(
        "INSERT INTO participants (participant_id, full_name, email, org_id, role, registered_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        participants,
    )

    # --- Секции -------------------------------------------------------------
    author_ids = [p[0] for p in participants if p[4] == "author"]
    for section_id, section_name in enumerate(SECTIONS, start=1):
        chair_id = author_ids[(section_id * 3) % len(author_ids)]
        cur.execute(
            "INSERT INTO sections (section_id, section_name, chair_id) VALUES (?, ?, ?)",
            (section_id, section_name, chair_id),
        )

    # --- Сеансы: 16 уникальных сочетаний аудитория/дата/время ----------------
    combos = [(room, d, slot) for room in ROOMS for d in DATES for slot in SLOTS]
    rng.shuffle(combos)
    sessions = []
    for session_id in range(1, 17):
        room, d, slot = combos[session_id - 1]
        section_id = (session_id - 1) % len(SECTIONS) + 1
        capacity = rng.choice(CAPACITIES)
        sessions.append((session_id, section_id, d.isoformat(), slot, room, capacity))
    cur.executemany(
        "INSERT INTO sessions (session_id, section_id, session_date, start_time, room, capacity)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        sessions,
    )

    # --- Доклады ------------------------------------------------------------
    talks = []
    talk_id = 0
    per_section = [5, 5, 4, 4, 4, 4]
    for section_id, count in enumerate(per_section, start=1):
        for title in _talk_titles(SECTIONS[section_id - 1], count):
            talk_id += 1
            status = rng.choices(
                ["accepted", "submitted", "rejected"], weights=[7, 2, 1]
            )[0]
            submitted = date(2026, 1, 15) + timedelta(days=rng.randint(0, 40))
            talks.append((talk_id, f"T-{talk_id:03d}", title, section_id,
                          status, submitted.isoformat()))
    cur.executemany(
        "INSERT INTO talks (talk_id, talk_code, title, section_id, status, submitted_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        talks,
    )

    # --- Авторство: 1–3 автора, первый — представляющий ----------------------
    authors = []
    for talk in talks:
        tid = talk[0]
        n_authors = rng.choices([1, 2, 3], weights=[3, 5, 2])[0]
        chosen = rng.sample(author_ids, n_authors)
        for order, pid in enumerate(chosen, start=1):
            authors.append((tid, pid, order, 1 if order == 1 else 0))
    cur.executemany(
        "INSERT INTO talk_authors (talk_id, participant_id, author_order, is_presenter)"
        " VALUES (?, ?, ?, ?)",
        authors,
    )

    # --- Расписание: часть принятых докладов размещается в сеансах ----------
    accepted = [t for t in talks if t[4] == "accepted"]
    rng.shuffle(accepted)
    session_slots: dict[int, set[int]] = {s[0]: set() for s in sessions}
    session_section = {s[0]: s[1] for s in sessions}
    scheduled = 0
    for talk in accepted:
        if scheduled >= 14:
            break
        tid, section_id = talk[0], talk[3]
        candidates = [
            s[0] for s in sessions
            if session_section[s[0]] == section_id and len(session_slots[s[0]]) < 8
        ]
        if not candidates:
            continue
        sid = rng.choice(candidates)
        slot = len(session_slots[sid]) + 1
        session_slots[sid].add(slot)
        cur.execute(
            "INSERT INTO talk_schedule (talk_id, session_id, slot_no) VALUES (?, ?, ?)",
            (tid, sid, slot),
        )
        cur.execute("UPDATE talks SET status = 'scheduled' WHERE talk_id = ?", (tid,))
        scheduled += 1

    # --- Регистрации --------------------------------------------------------
    pairs = [(p[0], s[0]) for p in participants for s in sessions]
    chosen_pairs = rng.sample(pairs, 60)
    registrations = []
    for i, (pid, sid) in enumerate(chosen_pairs, start=1):
        fee = rng.choice([0, 500, 1000, 1500, 2500, 3500])
        status = rng.choices(["registered", "attended", "cancelled"], weights=[5, 4, 1])[0]
        reg_date = date(2026, 2, 1) + timedelta(days=rng.randint(0, 40))
        registrations.append((i, pid, sid, reg_date.isoformat(), fee, status))
    cur.executemany(
        "INSERT INTO registrations (registration_id, participant_id, session_id,"
        " registered_at, fee, status) VALUES (?, ?, ?, ?, ?, ?)",
        registrations,
    )
    conn.commit()


def write_sources(data_dir: Path) -> None:
    """Записывает два внешних источника с различающимися схемами (CSV и JSON)."""
    data_dir.mkdir(parents=True, exist_ok=True)

    csv_rows = [
        ["ФИО", "email", "организация", "страна", "роль", "дата_регистрации"],
        ["Морозова Анна Сергеевна", "a.morozova@example.ru",
         "Московский технический университет", "Россия", "author", "2026-02-20"],
        ["Гаврилов Пётр Ильич", "p.gavrilov@example.ru",
         "Институт прикладной математики", "Россия", "author", "2026-02-21"],
        ["Смирнов Александр Дмитриевич", "smirnov.01@example.ru",
         "Институт системного анализа", "Россия", "listener", "2026-02-22"],
        ["Королёва Дарья Олеговна", "d.koroleva@example.ru",
         "Казанский федеральный университет", "Россия", "listener", "2026-02-23"],
        ["Ошибочная Запись Без Собаки", "bad-email.example.ru",
         "Московский технический университет", "Россия", "author", "2026-02-24"],
        ["Неверов Игорь Павлович", "i.neverov@example.ru",
         "Южный научный центр", "Россия", "speaker", "2026-02-25"],
    ]
    with open(data_dir / "participants.csv", "w", encoding="utf-8", newline="") as f:
        csv.writer(f, delimiter=";").writerows(csv_rows)

    talks = [
        {
            "code": "T-101",
            "title": "Индексы в SQLite: практические измерения",
            "section": "Базы данных и анализ данных",
            "status": "accepted",
            "submitted_at": "2026-02-10",
            "authors": ["a.morozova@example.ru", "p.gavrilov@example.ru"],
        },
        {
            "code": "T-102",
            "title": "Проверка гипотез в аналитике конференций",
            "section": "Машинное обучение",
            "status": "accepted",
            "submitted_at": "2026-02-11",
            "authors": ["d.koroleva@example.ru", "unknown.person@example.ru"],
        },
        {
            "code": "T-103",
            "title": "Аудит прав доступа к журналам событий",
            "section": "Несуществующая секция",
            "status": "accepted",
            "submitted_at": "2026-02-12",
            "authors": ["i.neverov@example.ru"],
        },
        {
            "code": "T-104",
            "title": "Архитектура сервиса регистрации",
            "section": "Программная инженерия",
            "status": "unknown-status",
            "submitted_at": "2026-02-13",
            "authors": ["i.neverov@example.ru"],
        },
        {
            "code": "T-001",
            "title": "Методы нормализации схем в задачах обработки данных (обновлено)",
            "section": "Базы данных и анализ данных",
            "status": "accepted",
            "submitted_at": "2026-01-20",
            "authors": ["a.morozova@example.ru"],
        },
    ]
    with open(data_dir / "talks.json", "w", encoding="utf-8") as f:
        json.dump(talks, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    # Автономный запуск: только пересоздание внешних источников.
    write_sources(Path(__file__).resolve().parent / "data")
    print(f"Источники данных записаны (SEED = {SEED}).")
