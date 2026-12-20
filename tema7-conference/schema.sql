-- ============================================================================
-- Тема 7. Регистрация на научную конференцию
-- Схема операционной базы данных (SQLite 3.37+)
-- ============================================================================
-- Правила предметной области, выраженные ограничениями:
--   * П1. E-mail участника уникален (UNIQUE) и имеет вид ...@.... (CHECK).
--   * П2. Роль участника входит в фиксированный набор (CHECK).
--   * П3. Доклад может быть включён в расписание только в статусе
--         «принят» (accepted) и только в сеанс своей секции (CHECK + программа).
--   * П4. Один доклад включается в расписание не более одного раза
--         (PRIMARY KEY talk_id в talk_schedule).
--   * П5. В одном сеансе не может быть двух докладов с одинаковым номером
--         слота (UNIQUE (session_id, slot_no)).
--   * П6. У доклада не более одного представляющего автора
--         (частичный UNIQUE-индекс one_presenter).
--   * П7. Участник регистрируется на сеанс не более одного раза
--         (UNIQUE (participant_id, session_id)).
--   * П8. Порядковый номер автора положителен и уникален в докладе
--         (CHECK + UNIQUE (talk_id, author_order)).
--   * П9. Вместимость сеанса положительна (CHECK), сборы неотрицательны.
-- ============================================================================

PRAGMA foreign_keys = ON;

DROP TABLE IF EXISTS graph_edges;
DROP TABLE IF EXISTS import_log;
DROP TABLE IF EXISTS registrations;
DROP TABLE IF EXISTS talk_schedule;
DROP TABLE IF EXISTS talk_authors;
DROP TABLE IF EXISTS talks;
DROP TABLE IF EXISTS sessions;
DROP TABLE IF EXISTS sections;
DROP TABLE IF EXISTS participants;
DROP TABLE IF EXISTS organizations;

-- Организации участников -----------------------------------------------------
CREATE TABLE organizations (
    org_id   INTEGER PRIMARY KEY,
    org_name TEXT    NOT NULL UNIQUE,
    country  TEXT    NOT NULL,
    city     TEXT
);

-- Участники конференции ------------------------------------------------------
CREATE TABLE participants (
    participant_id INTEGER PRIMARY KEY,
    full_name      TEXT    NOT NULL,
    email          TEXT    NOT NULL UNIQUE CHECK (email LIKE '%_@_%._%'),
    org_id         INTEGER NOT NULL REFERENCES organizations (org_id),
    role           TEXT    NOT NULL CHECK (role IN ('author', 'listener', 'organizer')),
    registered_at  TEXT    NOT NULL
);

-- Секции конференции ---------------------------------------------------------
CREATE TABLE sections (
    section_id   INTEGER PRIMARY KEY,
    section_name TEXT    NOT NULL UNIQUE,
    chair_id     INTEGER REFERENCES participants (participant_id)
);

-- Сеансы (заседания) секций --------------------------------------------------
CREATE TABLE sessions (
    session_id   INTEGER PRIMARY KEY,
    section_id   INTEGER NOT NULL REFERENCES sections (section_id),
    session_date TEXT    NOT NULL,
    start_time   TEXT    NOT NULL,
    room         TEXT    NOT NULL,
    capacity     INTEGER NOT NULL CHECK (capacity > 0),
    UNIQUE (room, session_date, start_time)
);

-- Доклады --------------------------------------------------------------------
CREATE TABLE talks (
    talk_id      INTEGER PRIMARY KEY,
    talk_code    TEXT    NOT NULL UNIQUE,
    title        TEXT    NOT NULL,
    section_id   INTEGER NOT NULL REFERENCES sections (section_id),
    status       TEXT    NOT NULL DEFAULT 'submitted'
                         CHECK (status IN ('submitted', 'accepted', 'rejected', 'scheduled')),
    submitted_at TEXT    NOT NULL
);

-- Авторство докладов ---------------------------------------------------------
CREATE TABLE talk_authors (
    talk_id        INTEGER NOT NULL REFERENCES talks (talk_id),
    participant_id INTEGER NOT NULL REFERENCES participants (participant_id),
    author_order   INTEGER NOT NULL CHECK (author_order > 0),
    is_presenter   INTEGER NOT NULL DEFAULT 0 CHECK (is_presenter IN (0, 1)),
    PRIMARY KEY (talk_id, participant_id),
    UNIQUE (talk_id, author_order)
);

-- Не более одного представляющего автора на доклад (П6): индекс запрещает больше одного;
-- наличие хотя бы одного автора обеспечивает программа.
CREATE UNIQUE INDEX one_presenter
    ON talk_authors (talk_id)
    WHERE is_presenter = 1;

-- Расписание: доклад включён в сеанс ----------------------------------------
CREATE TABLE talk_schedule (
    talk_id    INTEGER PRIMARY KEY REFERENCES talks (talk_id),
    session_id INTEGER NOT NULL REFERENCES sessions (session_id),
    slot_no    INTEGER NOT NULL CHECK (slot_no BETWEEN 1 AND 8),
    UNIQUE (session_id, slot_no)
);

-- Регистрации участников на сеансы ------------------------------------------
CREATE TABLE registrations (
    registration_id INTEGER PRIMARY KEY,
    participant_id  INTEGER NOT NULL REFERENCES participants (participant_id),
    session_id      INTEGER NOT NULL REFERENCES sessions (session_id),
    registered_at   TEXT    NOT NULL,
    fee             NUMERIC NOT NULL DEFAULT 0 CHECK (fee >= 0),
    status          TEXT    NOT NULL DEFAULT 'registered'
                            CHECK (status IN ('registered', 'cancelled', 'attended')),
    UNIQUE (participant_id, session_id)
);

-- Журнал ошибок импорта (служебная таблица) ---------------------------------
CREATE TABLE import_log (
    log_id     INTEGER PRIMARY KEY,
    source     TEXT NOT NULL,
    row_ref    TEXT,
    message    TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Граф соавторства (расширение Б, строится из talk_authors) -----------------
CREATE TABLE graph_edges (
    src_id  INTEGER NOT NULL REFERENCES participants (participant_id),
    dst_id  INTEGER NOT NULL REFERENCES participants (participant_id),
    talk_id INTEGER NOT NULL REFERENCES talks (talk_id),
    PRIMARY KEY (src_id, dst_id, talk_id),
    CHECK (src_id < dst_id)
);
