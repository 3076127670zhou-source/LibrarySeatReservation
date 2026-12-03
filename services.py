"""Reservation rules shared by HTTP routes and verification scripts."""

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta

from db import timestamp

ACTIVE = ('BOOKED', 'CHECKED_IN')
GRACE_MINUTES = 30
ADVANCE_DAYS = 7


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


@contextmanager
def transaction(connection):
    connection.execute('BEGIN IMMEDIATE')
    try:
        yield
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def audit(connection, actor, reservation_id, action, detail, now):
    connection.execute(
        'INSERT INTO audit_logs(actor_id, reservation_id, action, detail, created_at) VALUES (?, ?, ?, ?, ?)',
        (actor, reservation_id, action, detail, timestamp(now)),
    )


def slot_bounds(day, slot):
    return (datetime.fromisoformat(f'{day} {slot["start_time"]}'),
            datetime.fromisoformat(f'{day} {slot["end_time"]}'))


def refresh_expired(connection, now):
    """Lazy expiration also runs in a periodic server maintenance thread."""
    with transaction(connection):
        rows = connection.execute(
            '''SELECT r.*, t.start_time, t.end_time FROM reservations r
               JOIN time_slots t ON t.id = r.slot_id
               WHERE r.status IN ('BOOKED', 'CHECKED_IN') AND r.booking_date <= ?''',
            (now.date().isoformat(),),
        ).fetchall()
        for row in rows:
            start, end = slot_bounds(row['booking_date'], row)
            status = None
            if row['status'] == 'BOOKED' and (now > start + timedelta(minutes=GRACE_MINUTES) or now >= end):
                status = 'NO_SHOW'
            if row['status'] == 'CHECKED_IN' and now >= end:
                status = 'COMPLETED'
            if status:
                finished = end if status == 'COMPLETED' else min(end, start + timedelta(minutes=GRACE_MINUTES))
                connection.execute('UPDATE reservations SET status = ?, finished_at = ? WHERE id = ?',
                                   (status, timestamp(finished), row['id']))
                audit(connection, None, row['id'], status, 'Automatic time-based transition', now)


def require_open_seat(connection, seat_id):
    seat = connection.execute(
        '''SELECT s.id FROM seats s JOIN rooms rm ON rm.id = s.room_id
           WHERE s.id = ? AND s.is_active = 1 AND rm.is_active = 1''', (seat_id,),
    ).fetchone()
    if not seat:
        raise Problem('该座位当前暂停预约或不存在', 409)


def create_reservation(connection, user_id, seat_id, slot_id, day_text, now):
    try:
        day = date.fromisoformat(day_text)
    except (ValueError, TypeError):
        raise Problem('请选择有效的预约日期')
    if day.isoformat() != day_text or not now.date() <= day <= now.date() + timedelta(days=ADVANCE_DAYS):
        raise Problem('可预约今天至未来 7 天的座位')
    with transaction(connection):
        slot = connection.execute('SELECT * FROM time_slots WHERE id = ?', (slot_id,)).fetchone()
        if not slot:
            raise Problem('预约时段不存在')
        start, end = slot_bounds(day_text, slot)
        if now > start + timedelta(minutes=GRACE_MINUTES) or now >= end:
            raise Problem('该时段已停止预约，请选择后续时段')
        require_open_seat(connection, seat_id)
        existing = connection.execute(
            '''SELECT id, seat_id FROM reservations WHERE user_id = ? AND booking_date = ?
               AND slot_id = ? AND status IN ('BOOKED', 'CHECKED_IN')''',
            (user_id, day_text, slot_id),
        ).fetchone()
        if existing:
            if existing['seat_id'] == seat_id:
                return existing['id'], False
            raise Problem('你在该时段已有预约，请先取消原预约', 409)
        try:
            reservation_id = connection.execute(
                '''INSERT INTO reservations(user_id, seat_id, slot_id, booking_date, created_at)
                   VALUES (?, ?, ?, ?, ?)''', (user_id, seat_id, slot_id, day_text, timestamp(now)),
            ).lastrowid
        except sqlite3.IntegrityError:
            raise Problem('该座位刚刚被预约，请选择其他座位', 409)
        audit(connection, user_id, reservation_id, 'BOOKED', 'Seat reserved', now)
        return reservation_id, True


def change_seat(connection, user_id, reservation_id, old_seat_id, new_seat_id, now):
    with transaction(connection):
        booking = connection.execute(
            '''SELECT r.*, t.start_time, t.end_time FROM reservations r
               JOIN time_slots t ON t.id = r.slot_id WHERE r.id = ?''', (reservation_id,),
        ).fetchone()
        if not booking or booking['user_id'] != user_id:
            raise Problem('找不到你的这条预约', 404)
        start, end = slot_bounds(booking['booking_date'], booking)
        if booking['status'] != 'BOOKED' or now > start + timedelta(minutes=GRACE_MINUTES) or now >= end:
            raise Problem('只有待签到且未逾时的预约可以换座', 409)
        if booking['seat_id'] == new_seat_id:
            return
        if booking['seat_id'] != old_seat_id:
            raise Problem('原座位已变化，请从「我的预约」重新选择', 409)
        require_open_seat(connection, new_seat_id)
        try:
            connection.execute('UPDATE reservations SET seat_id = ? WHERE id = ?',
                               (new_seat_id, reservation_id))
        except sqlite3.IntegrityError:
            raise Problem('新座位刚刚被预约，原预约仍保留', 409)
        audit(connection, user_id, reservation_id, 'SEAT_CHANGED',
              f'Seat {old_seat_id} → {new_seat_id}', now)


def transition(connection, actor, reservation_id, action, now):
    target = {'cancel': 'CANCELLED', 'checkin': 'CHECKED_IN', 'finish': 'COMPLETED'}.get(action)
    if not target:
        raise Problem('操作不存在', 404)
    with transaction(connection):
        row = connection.execute(
            '''SELECT r.*, t.start_time, t.end_time FROM reservations r
               JOIN time_slots t ON t.id = r.slot_id WHERE r.id = ?''', (reservation_id,),
        ).fetchone()
        if not row:
            raise Problem('预约记录不存在', 404)
        admin_cancel = actor['role'] == 'admin' and action == 'cancel'
        if row['user_id'] != actor['id'] and not admin_cancel:
            raise Problem('你没有权限操作这条预约', 403)
        if row['status'] == target:
            return  # An HTTP retry has the same effect as the original operation.
        source = 'CHECKED_IN' if action == 'finish' else 'BOOKED'
        if row['status'] != source:
            raise Problem('当前预约状态不支持此操作', 409)
        start, end = slot_bounds(row['booking_date'], row)
        if action == 'checkin' and not start - timedelta(minutes=15) <= now <= start + timedelta(minutes=GRACE_MINUTES):
            raise Problem('请在时段开始前 15 分钟至开始后 30 分钟内签到', 409)
        if action == 'checkin' and now >= end:
            raise Problem('该时段已结束', 409)
        if action == 'finish':
            connection.execute('UPDATE reservations SET status = ?, finished_at = ? WHERE id = ?',
                               (target, timestamp(now), reservation_id))
        elif action == 'checkin':
            overlap = connection.execute(
                '''SELECT 1 FROM reservations r JOIN time_slots t ON t.id = r.slot_id
                   WHERE r.booking_date = ? AND r.status = 'CHECKED_IN'
                   AND t.end_time > ? AND (r.seat_id = ? OR r.user_id = ?) LIMIT 1''',
                (row['booking_date'], now.strftime('%H:%M:%S'), row['seat_id'], row['user_id']),
            ).fetchone()
            if overlap:
                raise Problem('上一时段的座位或个人预约仍在使用中，请在结束后签到', 409)
            connection.execute('UPDATE reservations SET status = ?, checked_in_at = ? WHERE id = ?',
                               (target, timestamp(now), reservation_id))
        else:
            connection.execute('UPDATE reservations SET status = ?, finished_at = ? WHERE id = ?',
                               (target, timestamp(now), reservation_id))
        audit(connection, actor['id'], reservation_id, target, f'Action by {actor["role"]}', now)
