"""SQLite connections, initial schema and reproducible classroom data."""

import random
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parent
LOCAL_TZ = timezone(timedelta(hours=8))


def local_now():
    return datetime.now(LOCAL_TZ).replace(tzinfo=None, microsecond=0)


def timestamp(value):
    return value.strftime('%Y-%m-%d %H:%M:%S')


def connect(path):
    connection = sqlite3.connect(path, timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys = ON')
    connection.execute('PRAGMA busy_timeout = 10000')
    return connection


def add_room(connection, name, floor, description, rows, cols):
    room_id = connection.execute(
        'INSERT INTO rooms(name, floor, description, grid_rows, grid_cols) VALUES (?, ?, ?, ?, ?)',
        (name, floor, description, rows, cols),
    ).lastrowid
    connection.executemany(
        '''INSERT INTO seats(room_id, label, row_no, col_no, has_power, near_window)
           VALUES (?, ?, ?, ?, ?, ?)''',
        [(room_id, f'{chr(64 + row)}{col:02}', row, col,
          int(col % 2 == 0), int(col == cols))
         for row in range(1, rows + 1) for col in range(1, cols + 1)],
    )
    return room_id


def initialize(path, seed=True):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = connect(path)
    try:
        connection.execute('PRAGMA journal_mode = WAL')
        version = connection.execute('PRAGMA user_version').fetchone()[0]
        if version not in (0, 1):
            raise RuntimeError(f'Unsupported database schema version {version}')
        connection.executescript((ROOT / 'sql' / 'schema.sql').read_text(encoding='utf-8'))
        connection.execute('BEGIN IMMEDIATE')
        connection.executemany(
            'INSERT OR IGNORE INTO time_slots(id, name, start_time, end_time) VALUES (?, ?, ?, ?)',
            [(1, '上午', '08:00', '12:00'), (2, '下午', '12:00', '17:00'),
             (3, '晚间', '17:00', '22:00')],
        )
        if seed and connection.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 0:
            seed_demo(connection)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def seed_demo(connection):
    now = local_now()
    password_hash = generate_password_hash('Study2026!', method='pbkdf2:sha256:600000')
    accounts = [('admin', '图书馆管理员', 'admin'), ('student01', '林同学', 'student'),
                ('student02', '陈同学', 'student'), ('student03', '周同学', 'student'),
                ('student04', '许同学', 'student'), ('student05', '王同学', 'student')]
    connection.executemany(
        'INSERT INTO users(student_no, display_name, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)',
        [(number, name, password_hash, role, timestamp(now)) for number, name, role in accounts],
    )
    add_room(connection, '静思阅览室', 2, '安静学习区 · 适合阅读与独立学习', 5, 6)
    add_room(connection, '知行自习室', 3, '开放自习区 · 宽敞桌面与充足采光', 4, 6)
    add_room(connection, '研习空间', 4, '专注学习区 · 适合长时间研习', 4, 4)
    rng = random.Random(5003)
    # Clearly synthetic history for charts, relative to the first launch date.
    for offset in range(-14, 3):
        day = (now.date() + timedelta(days=offset)).isoformat()
        for user_id in range(2, 7):
            for slot_id in (1, 2, 3):
                if rng.random() > 0.52:
                    continue
                seat_id = (user_id - 2) * 3 + slot_id
                status = rng.choices(['COMPLETED', 'CANCELLED', 'NO_SHOW'], [8, 1, 1])[0] if offset < 0 else 'BOOKED'
                start_hour = {1: 8, 2: 12, 3: 17}[slot_id]
                created = f'{day} 07:00:00'
                checked = f'{day} {start_hour:02}:05:00' if status == 'COMPLETED' else None
                finished = f'{day} 22:00:00' if offset < 0 else None
                reservation_id = connection.execute(
                    '''INSERT INTO reservations(user_id, seat_id, slot_id, booking_date,
                       status, created_at, checked_in_at, finished_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                    (user_id, seat_id, slot_id, day, status, created, checked, finished),
                ).lastrowid
                connection.execute(
                    'INSERT INTO audit_logs(actor_id, reservation_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?)',
                    (user_id, reservation_id, 'SEED', 'Synthetic demonstration record', created),
                )
