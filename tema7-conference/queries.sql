-- ============================================================================
-- Тема 7. Регистрация на научную конференцию
-- 12 пронумерованных операций.
-- Категории: Q1-Q2 фильтрация; Q3-Q5 соединения; Q6-Q8 группировка;
--            Q9-Q10 EXISTS/NOT EXISTS; Q11-Q12 изменение данных.
-- В Q11-Q12 значения передаются параметрами из main.py (никакой подстановки
-- пользовательских значений в текст SQL).
-- ============================================================================

-- Q1. Принятые доклады, поданные не раньше 01.02.2026 (фильтрация)
SELECT talk_code, title, submitted_at
FROM talks
WHERE status = 'accepted' AND submitted_at >= '2026-02-01'
ORDER BY submitted_at DESC, talk_code;

-- Q2. Сеансы в аудиториях корпуса А 14.03.2026 вместимостью не менее 50 (фильтрация)
SELECT session_id, room, start_time, capacity
FROM sessions
WHERE session_date = '2026-03-14'
  AND room LIKE 'А-%'
  AND capacity >= 50
ORDER BY start_time, room;

-- Q3. Доклады с секцией и председателем секции (соединение)
SELECT t.talk_code,
       t.title,
       s.section_name,
       p.full_name AS chair_name
FROM talks t
JOIN sections s ON s.section_id = t.section_id
LEFT JOIN participants p ON p.participant_id = s.chair_id
ORDER BY t.talk_code;

-- Q4. Расписание: доклад, сеанс, секция, аудитория (соединение)
SELECT t.talk_code,
       t.title,
       s.section_name,
       se.session_date,
       se.start_time,
       se.room,
       sch.slot_no
FROM talk_schedule sch
JOIN talks t ON t.talk_id = sch.talk_id
JOIN sessions se ON se.session_id = sch.session_id
JOIN sections s ON s.section_id = se.section_id
ORDER BY se.session_date, se.start_time, sch.slot_no;

-- Q5. Участники без отменённых регистраций; отсутствие связи обрабатывается
--     как NULL (LEFT JOIN с отсутствующими связями)
SELECT p.participant_id,
       p.full_name,
       r.registration_id,
       r.status AS cancelled_status
FROM participants p
LEFT JOIN registrations r
       ON r.participant_id = p.participant_id
      AND r.status = 'cancelled'
WHERE r.registration_id IS NULL
ORDER BY p.participant_id;

-- Q6. Число докладов по секциям и статусам (группировка)
SELECT s.section_name,
       t.status,
       COUNT(*) AS talks_count
FROM talks t
JOIN sections s ON s.section_id = t.section_id
GROUP BY s.section_name, t.status
ORDER BY s.section_name, t.status;

-- Q7. Сеансы с суммой регистрационных взносов выше 5000 (группировка + HAVING)
SELECT se.session_id,
       se.room,
       se.session_date,
       COUNT(r.registration_id) AS registrations_count,
       SUM(r.fee) AS fee_sum
FROM sessions se
JOIN registrations r ON r.session_id = se.session_id
GROUP BY se.session_id
HAVING SUM(r.fee) > 5000
ORDER BY fee_sum DESC;

-- Q8. Среднее число авторов на доклад по секциям (группировка)
SELECT s.section_name,
       ROUND(AVG(a.authors_count), 2) AS avg_authors
FROM sections s
JOIN talks t ON t.section_id = s.section_id
JOIN (SELECT talk_id, COUNT(*) AS authors_count
      FROM talk_authors
      GROUP BY talk_id) a ON a.talk_id = t.talk_id
GROUP BY s.section_id
ORDER BY avg_authors DESC;

-- Q9. Участники, у которых есть хотя бы один принятый или запланированный
--     доклад (EXISTS)
SELECT p.participant_id, p.full_name
FROM participants p
WHERE EXISTS (
    SELECT 1
    FROM talk_authors ta
    JOIN talks t ON t.talk_id = ta.talk_id
    WHERE ta.participant_id = p.participant_id
      AND t.status IN ('accepted', 'scheduled')
)
ORDER BY p.full_name;

-- Q10. Принятые доклады, не включённые в расписание (NOT EXISTS)
SELECT t.talk_code, t.title
FROM talks t
WHERE t.status = 'accepted'
  AND NOT EXISTS (
      SELECT 1 FROM talk_schedule sch WHERE sch.talk_id = t.talk_id
  )
ORDER BY t.talk_code;

-- Q11. Зарегистрировать участника на сеанс (изменение данных).
--      Параметры: :participant_id, :session_id, :registered_at, :fee
INSERT INTO registrations (participant_id, session_id, registered_at, fee, status)
VALUES (:participant_id, :session_id, :registered_at, :fee, 'registered');

-- Q12. Отменить регистрацию (изменение данных).
--      Параметр: :registration_id
UPDATE registrations
SET status = 'cancelled'
WHERE registration_id = :registration_id
  AND status = 'registered';
