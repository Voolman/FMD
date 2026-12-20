-- Малый контрольный набор данных для автотестов.
INSERT INTO organizations (org_id, org_name, country, city) VALUES
    (1, 'Организация А', 'Россия', 'Москва'),
    (2, 'Организация Б', 'Россия', 'Казань');

INSERT INTO participants (participant_id, full_name, email, org_id, role, registered_at) VALUES
    (1, 'Иванов Иван Иванович', 'ivanov@example.ru', 1, 'author', '2026-01-10'),
    (2, 'Петрова Мария Сергеевна', 'petrova@example.ru', 2, 'author', '2026-01-11'),
    (3, 'Сидоров Пётр Алексеевич', 'sidorov@example.ru', 1, 'author', '2026-01-12'),
    (4, 'Козлова Анна Дмитриевна', 'kozlova@example.ru', 2, 'listener', '2026-01-13');

INSERT INTO sections (section_id, section_name, chair_id) VALUES
    (1, 'Секция 1', 1),
    (2, 'Секция 2', 2);

INSERT INTO sessions (session_id, section_id, session_date, start_time, room, capacity) VALUES
    (1, 1, '2026-03-13', '10:00', 'А-101', 30),
    (2, 2, '2026-03-14', '13:00', 'Б-201', 40);

INSERT INTO talks (talk_id, talk_code, title, section_id, status, submitted_at) VALUES
    (1, 'T-001', 'Первый доклад', 1, 'accepted', '2026-01-10'),
    (2, 'T-002', 'Второй доклад', 2, 'submitted', '2026-01-11'),
    (3, 'T-003', 'Третий доклад', 1, 'accepted', '2026-01-12');

INSERT INTO talk_authors (talk_id, participant_id, author_order, is_presenter) VALUES
    (1, 3, 1, 1),
    (1, 1, 2, 0),
    (2, 4, 1, 1),
    (3, 1, 1, 1);

INSERT INTO registrations (registration_id, participant_id, session_id, registered_at, fee, status) VALUES
    (1, 1, 1, '2026-02-01', 500, 'registered'),
    (2, 2, 2, '2026-02-02', 0, 'cancelled');

INSERT INTO graph_edges (src_id, dst_id, talk_id) VALUES (1, 3, 1);
