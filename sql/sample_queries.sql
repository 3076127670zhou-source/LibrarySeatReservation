-- SQLite 3.9+ (SQLite 3.35+ recommended). Positional parameters are bound by Python.
-- The application stores local UTC+8 timestamps in ISO format.

-- 1. Available seats for a room, date and fixed slot.
SELECT s.id, s.label, s.has_power, s.near_window
FROM seats s
JOIN rooms rm ON rm.id = s.room_id
WHERE s.room_id = :room_id AND s.is_active = 1 AND rm.is_active = 1
  AND NOT EXISTS (
    SELECT 1 FROM reservations r
    WHERE r.seat_id = s.id AND r.booking_date = :booking_date
      AND r.slot_id = :slot_id AND r.status IN ('BOOKED', 'CHECKED_IN')
  )
ORDER BY s.row_no, s.col_no;

-- 2. Personal history, newest booking date first.
SELECT r.id, r.booking_date, r.status, rm.name AS room, s.label,
       t.start_time, t.end_time
FROM reservations r
JOIN seats s ON s.id = r.seat_id
JOIN rooms rm ON rm.id = s.room_id
JOIN time_slots t ON t.id = r.slot_id
WHERE r.user_id = :user_id
ORDER BY r.booking_date DESC, r.slot_id DESC, r.id DESC
LIMIT 12 OFFSET :offset;

-- 3. Counts by state within a date and slot.
SELECT status, COUNT(*) AS reservations
FROM reservations
WHERE booking_date = :booking_date AND slot_id = :slot_id
GROUP BY status;

-- 4. Booking volume by room, with zero-booking rooms included.
SELECT rm.name, COUNT(r.id) AS bookings
FROM rooms rm
LEFT JOIN seats s ON s.room_id = rm.id
LEFT JOIN reservations r ON r.seat_id = s.id
  AND r.booking_date BETWEEN :start_date AND :end_date
  AND r.status != 'CANCELLED'
GROUP BY rm.id
ORDER BY bookings DESC, rm.id;

-- 5. Attendance among resolved reservations. A zero denominator produces NULL.
SELECT 100.0 * SUM(status = 'COMPLETED') /
       NULLIF(SUM(status IN ('COMPLETED', 'NO_SHOW')), 0) AS attendance_rate
FROM reservations
WHERE booking_date BETWEEN :start_date AND :end_date;

-- 6. Inspect the optimizer's strategy for personal history.
EXPLAIN QUERY PLAN
SELECT id, booking_date, status FROM reservations
WHERE user_id = :user_id
ORDER BY booking_date DESC, id DESC LIMIT 12;

-- 7. Integrity checks, expected 'ok' and zero rows respectively.
PRAGMA integrity_check;
PRAGMA foreign_key_check;
