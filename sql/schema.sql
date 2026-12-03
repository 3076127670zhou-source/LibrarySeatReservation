PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    student_no TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'student' CHECK (role IN ('student', 'admin')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    floor INTEGER NOT NULL CHECK (floor BETWEEN 1 AND 20),
    description TEXT NOT NULL DEFAULT '',
    grid_rows INTEGER NOT NULL CHECK (grid_rows BETWEEN 1 AND 8),
    grid_cols INTEGER NOT NULL CHECK (grid_cols BETWEEN 1 AND 8),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS seats (
    id INTEGER PRIMARY KEY,
    room_id INTEGER NOT NULL REFERENCES rooms(id) ON DELETE RESTRICT,
    label TEXT NOT NULL,
    row_no INTEGER NOT NULL CHECK (row_no > 0),
    col_no INTEGER NOT NULL CHECK (col_no > 0),
    has_power INTEGER NOT NULL DEFAULT 0 CHECK (has_power IN (0, 1)),
    near_window INTEGER NOT NULL DEFAULT 0 CHECK (near_window IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    UNIQUE (room_id, label),
    UNIQUE (room_id, row_no, col_no)
);

CREATE TABLE IF NOT EXISTS time_slots (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    CHECK (start_time < end_time)
);

CREATE TABLE IF NOT EXISTS reservations (
    id INTEGER PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    seat_id INTEGER NOT NULL REFERENCES seats(id) ON DELETE RESTRICT,
    slot_id INTEGER NOT NULL REFERENCES time_slots(id) ON DELETE RESTRICT,
    booking_date TEXT NOT NULL CHECK (date(booking_date) IS NOT NULL AND date(booking_date) = booking_date),
    status TEXT NOT NULL DEFAULT 'BOOKED'
        CHECK (status IN ('BOOKED', 'CHECKED_IN', 'COMPLETED', 'CANCELLED', 'NO_SHOW')),
    created_at TEXT NOT NULL,
    checked_in_at TEXT,
    finished_at TEXT,
    CHECK (status != 'CHECKED_IN' OR checked_in_at IS NOT NULL),
    CHECK (status NOT IN ('COMPLETED', 'CANCELLED', 'NO_SHOW') OR finished_at IS NOT NULL)
);

-- Active bookings alone hold capacity. Cancellation and early completion release it.
CREATE UNIQUE INDEX IF NOT EXISTS uq_active_seat_slot
    ON reservations(seat_id, booking_date, slot_id)
    WHERE status IN ('BOOKED', 'CHECKED_IN');
CREATE UNIQUE INDEX IF NOT EXISTS uq_active_user_slot
    ON reservations(user_id, booking_date, slot_id)
    WHERE status IN ('BOOKED', 'CHECKED_IN');
CREATE INDEX IF NOT EXISTS idx_reservations_user_date
    ON reservations(user_id, booking_date DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_reservations_date_slot_status
    ON reservations(booking_date, slot_id, status);
CREATE INDEX IF NOT EXISTS idx_seats_room_active ON seats(room_id, is_active);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_token TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON sessions(expires_at);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY,
    actor_id INTEGER REFERENCES users(id) ON DELETE RESTRICT,
    reservation_id INTEGER REFERENCES reservations(id) ON DELETE RESTRICT,
    action TEXT NOT NULL,
    detail TEXT NOT NULL,
    created_at TEXT NOT NULL
);

PRAGMA user_version = 1;
