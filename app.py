"""Local, database-backed library seat reservation application."""

import argparse
import hashlib
import re
import secrets
import sqlite3
import sys
import threading
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'vendor'))

from flask import Flask, g, jsonify, render_template, request
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from db import add_room, connect, initialize, local_now, timestamp
from services import (ADVANCE_DAYS, GRACE_MINUTES, Problem, audit, change_seat,
                      create_reservation, refresh_expired, slot_bounds,
                      transaction, transition)


def create_app(database=None, seed=True):
    app = Flask(__name__)
    app.config.update(DATABASE=str(database or ROOT / 'data' / 'library.db'),
                      MAX_CONTENT_LENGTH=16 * 1024, JSON_SORT_KEYS=False)
    app.json.ensure_ascii = False
    initialize(app.config['DATABASE'], seed=seed)

    def now():
        return app.config.get('TEST_NOW') or local_now()

    def database_connection():
        if 'db' not in g:
            g.db = connect(app.config['DATABASE'])
        return g.db

    def body():
        value = request.get_json(silent=True)
        if not isinstance(value, dict):
            raise Problem('请求需要使用 JSON 对象')
        return value

    def integer(value, label, minimum=1, maximum=2_147_483_647):
        if isinstance(value, bool) or not re.fullmatch(r'\d+', str(value or '')):
            raise Problem(f'{label}格式不正确')
        number = int(value)
        if not minimum <= number <= maximum:
            raise Problem(f'{label}超出范围')
        return number

    def text(value, label, maximum=80):
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
            raise Problem(f'{label}需要填写 1 至 {maximum} 个字符')
        return value.strip()

    def valid_date(value):
        try:
            result = date.fromisoformat(value)
            if result.isoformat() != value:
                raise ValueError()
            return result
        except (TypeError, ValueError):
            raise Problem('日期格式应为 YYYY-MM-DD')

    @app.teardown_appcontext
    def close_database(error=None):
        connection = g.pop('db', None)
        if connection:
            connection.close()

    @app.errorhandler(Problem)
    def handle_problem(error):
        return jsonify(error=error.message), error.status

    @app.errorhandler(sqlite3.OperationalError)
    def handle_database_error(error):
        app.logger.exception('Database operation failed')
        return jsonify(error='数据库暂时繁忙，请稍后重试'), 503

    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        if request.path.startswith('/api/'):
            return jsonify(error=error.description), error.code
        return error

    @app.after_request
    def response_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        if request.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.before_request
    def authenticate():
        if not request.path.startswith('/api/'):
            return
        if request.method not in ('GET', 'HEAD', 'OPTIONS'):
            origin = request.headers.get('Origin')
            if origin and origin != request.host_url.rstrip('/'):
                raise Problem('请求来源不匹配', 403)
            if not request.is_json:
                raise Problem('请求需要使用 JSON 格式', 415)
        connection = database_connection()
        g.user = None
        g.session = None
        raw_token = request.cookies.get('library_session', '')
        if raw_token:
            session = connection.execute(
                '''SELECT s.*, u.student_no, u.display_name, u.role FROM sessions s
                   JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?''',
                (hashlib.sha256(raw_token.encode()).hexdigest(), timestamp(now())),
            ).fetchone()
            if session:
                g.session = session
                g.user = dict(id=session['user_id'], student_no=session['student_no'],
                              display_name=session['display_name'], role=session['role'])
        public = request.path in ('/api/login', '/api/register', '/api/meta')
        if not public and not g.user:
            raise Problem('请先登录', 401)
        if request.path.startswith('/api/admin/') and g.user['role'] != 'admin':
            raise Problem('需要管理员权限', 403)
        if not public and request.method not in ('GET', 'HEAD', 'OPTIONS'):
            if not secrets.compare_digest(request.headers.get('X-CSRF-Token', ''), g.session['csrf_token']):
                raise Problem('会话校验失败，请刷新页面后重试', 403)
        refresh_expired(connection, now())

    @app.get('/')
    def index():
        return render_template('index.html')

    @app.get('/api/meta')
    def metadata():
        return jsonify(today=now().date().isoformat(), server_time=timestamp(now()),
                       max_date=(now().date() + timedelta(days=ADVANCE_DAYS)).isoformat(),
                       timezone='Asia/Shanghai (UTC+8)', grace_minutes=GRACE_MINUTES,
                       slots=[dict(row) for row in database_connection().execute('SELECT * FROM time_slots ORDER BY id')])

    @app.post('/api/register')
    def register():
        data = body()
        student_no = text(data.get('student_no'), '学号', 24)
        if not re.fullmatch(r'[A-Za-z0-9_-]{4,24}', student_no):
            raise Problem('学号需为 4 至 24 位字母、数字、下划线或短横线')
        display_name = text(data.get('display_name'), '姓名', 30)
        password = data.get('password')
        if not isinstance(password, str) or not 8 <= len(password) <= 128:
            raise Problem('密码长度应为 8 至 128 个字符')
        connection = database_connection()
        try:
            with transaction(connection):
                connection.execute(
                    'INSERT INTO users(student_no, display_name, password_hash, created_at) VALUES (?, ?, ?, ?)',
                    (student_no, display_name, generate_password_hash(password), timestamp(now())),
                )
        except sqlite3.IntegrityError:
            raise Problem('该学号已注册', 409)
        return jsonify(message='注册成功，请登录'), 201

    @app.post('/api/login')
    def login():
        data = body()
        student_no = text(data.get('student_no'), '账号', 24)
        password = data.get('password')
        if not isinstance(password, str) or len(password) > 128:
            raise Problem('账号或密码不正确', 401)
        connection = database_connection()
        user = connection.execute('SELECT * FROM users WHERE student_no = ?', (student_no,)).fetchone()
        if not user or not check_password_hash(user['password_hash'], password):
            raise Problem('账号或密码不正确', 401)
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(24)
        with transaction(connection):
            connection.execute('DELETE FROM sessions WHERE expires_at <= ?', (timestamp(now()),))
            # Re-login rotates the current browser session without affecting other devices.
            old_token = request.cookies.get('library_session')
            if old_token:
                connection.execute('DELETE FROM sessions WHERE token_hash = ?',
                                   (hashlib.sha256(old_token.encode()).hexdigest(),))
            connection.execute('INSERT INTO sessions VALUES (?, ?, ?, ?)',
                               (hashlib.sha256(token.encode()).hexdigest(), user['id'], csrf,
                                timestamp(now() + timedelta(hours=8))))
        response = jsonify(message='登录成功')
        response.set_cookie('library_session', token, httponly=True, samesite='Lax',
                            secure=request.is_secure, max_age=8 * 3600)
        return response

    @app.get('/api/me')
    def me():
        return jsonify(user=g.user, csrf_token=g.session['csrf_token'])

    @app.post('/api/logout')
    def logout():
        database_connection().execute('DELETE FROM sessions WHERE token_hash = ?', (g.session['token_hash'],))
        response = jsonify(message='已退出登录')
        response.delete_cookie('library_session')
        return response

    @app.get('/api/rooms')
    def rooms():
        day = valid_date(request.args.get('date', now().date().isoformat())).isoformat()
        slot_id = integer(request.args.get('slot_id', 1), '时段', maximum=3)
        rows = database_connection().execute(
            '''SELECT rm.*, COUNT(s.id) AS total_seats,
               COALESCE(SUM(CASE WHEN s.is_active = 1 THEN 1 ELSE 0 END), 0) AS enabled_seats,
               COALESCE(SUM(CASE WHEN rm.is_active = 1 AND s.is_active = 1 AND r.id IS NULL THEN 1 ELSE 0 END), 0) AS available_seats
               FROM rooms rm LEFT JOIN seats s ON s.room_id = rm.id
               LEFT JOIN reservations r ON r.seat_id = s.id AND r.booking_date = ? AND r.slot_id = ?
               AND r.status IN ('BOOKED', 'CHECKED_IN')
               GROUP BY rm.id ORDER BY rm.floor, rm.id''', (day, slot_id),
        )
        return jsonify(rooms=[dict(row) for row in rows])

    @app.get('/api/seats')
    def seats():
        day = valid_date(request.args.get('date', now().date().isoformat())).isoformat()
        slot_id = integer(request.args.get('slot_id', 1), '时段', maximum=3)
        room_id = integer(request.args.get('room_id'), '自习室')
        rows = database_connection().execute(
            '''SELECT s.*, r.id AS reservation_id, r.status AS booking_status,
               CASE WHEN r.user_id = ? THEN 1 ELSE 0 END AS is_mine
               FROM seats s LEFT JOIN reservations r ON r.seat_id = s.id AND r.booking_date = ?
               AND r.slot_id = ? AND r.status IN ('BOOKED', 'CHECKED_IN')
               WHERE s.room_id = ? ORDER BY s.row_no, s.col_no''', (g.user['id'], day, slot_id, room_id),
        )
        # Other students' reservation identifiers are unnecessary for the seat map.
        values = []
        for row in rows:
            value = dict(row)
            if not value['is_mine'] and g.user['role'] != 'admin':
                value['reservation_id'] = None
            values.append(value)
        return jsonify(seats=values)

    @app.post('/api/reservations')
    def reserve():
        data = body()
        if g.user['role'] != 'student':
            raise Problem('请使用学生账号预约座位', 403)
        reservation_id, created = create_reservation(
            database_connection(), g.user['id'], integer(data.get('seat_id'), '座位'),
            integer(data.get('slot_id'), '时段'), data.get('booking_date'), now(),
        )
        return jsonify(id=reservation_id, message='预约成功' if created else '该座位已预约成功'), 201 if created else 200

    def reservation_list(admin=False):
        clauses, params = [], []
        if not admin:
            clauses.append('r.user_id = ?')
            params.append(g.user['id'])
        day = request.args.get('date')
        if day:
            clauses.append('r.booking_date = ?')
            params.append(valid_date(day).isoformat())
        status = request.args.get('status')
        if status:
            if status not in ('BOOKED', 'CHECKED_IN', 'COMPLETED', 'CANCELLED', 'NO_SHOW'):
                raise Problem('无效的预约状态')
            clauses.append('r.status = ?')
            params.append(status)
        search = request.args.get('q', '').strip()
        if len(search) > 80:
            raise Problem('搜索关键词过长')
        if search and admin:
            clauses.append('(u.student_no LIKE ? OR u.display_name LIKE ? OR rm.name LIKE ?)')
            params.extend([f'%{search}%'] * 3)
        where = 'WHERE ' + ' AND '.join(clauses) if clauses else ''
        page = integer(request.args.get('page', 1), '页码', maximum=100000)
        size = 12
        source = '''FROM reservations r JOIN users u ON u.id = r.user_id
                    JOIN seats s ON s.id = r.seat_id JOIN rooms rm ON rm.id = s.room_id
                    JOIN time_slots t ON t.id = r.slot_id'''
        connection = database_connection()
        total = connection.execute(f'SELECT COUNT(*) {source} {where}', params).fetchone()[0]
        rows = connection.execute(
            f'''SELECT r.*, s.label AS seat_label, rm.id AS room_id, rm.name AS room_name,
                t.name AS slot_name, t.start_time, t.end_time, u.student_no, u.display_name
                {source} {where} ORDER BY r.booking_date DESC, r.slot_id DESC, r.id DESC LIMIT ? OFFSET ?''',
            params + [size, (page - 1) * size],
        )
        result = []
        for row in rows:
            record = dict(row)
            start, end = slot_bounds(row['booking_date'], row)
            record['can_checkin'] = row['status'] == 'BOOKED' and start - timedelta(minutes=15) <= now() <= start + timedelta(minutes=GRACE_MINUTES) and now() < end
            result.append(record)
        return jsonify(items=result, total=total, page=page, page_size=size)

    @app.get('/api/reservations')
    def my_reservations():
        return reservation_list()

    @app.get('/api/admin/reservations')
    def all_reservations():
        return reservation_list(admin=True)

    @app.post('/api/reservations/<int:reservation_id>/<action>')
    def change_reservation(reservation_id, action):
        if action not in ('cancel', 'checkin', 'finish'):
            raise Problem('操作不存在', 404)
        transition(database_connection(), g.user, reservation_id, action, now())
        return jsonify(message={'cancel': '预约已取消', 'checkin': '签到成功', 'finish': '已结束使用，座位已释放'}[action])

    @app.post('/api/reservations/<int:reservation_id>/seat')
    def move_reservation(reservation_id):
        if g.user['role'] != 'student':
            raise Problem('请使用学生账号换座', 403)
        data = body()
        change_seat(database_connection(), g.user['id'], reservation_id,
                    integer(data.get('old_seat_id'), '原座位'),
                    integer(data.get('seat_id'), '新座位'), now())
        return jsonify(message='换座成功')

    @app.get('/api/summary')
    def summary():
        connection = database_connection()
        counts = dict(connection.execute(
            '''SELECT COUNT(*) AS total,
               COALESCE(SUM(status IN ('BOOKED', 'CHECKED_IN')), 0) AS active,
               COALESCE(SUM(status = 'COMPLETED'), 0) AS completed,
               COALESCE(SUM(status = 'NO_SHOW'), 0) AS no_show
               FROM reservations WHERE user_id = ?''', (g.user['id'],),
        ).fetchone())
        current = connection.execute(
            '''SELECT r.id, r.booking_date, r.status, s.label AS seat_label, rm.name AS room_name,
               t.name AS slot_name, t.start_time, t.end_time FROM reservations r
               JOIN seats s ON s.id = r.seat_id JOIN rooms rm ON rm.id = s.room_id
               JOIN time_slots t ON t.id = r.slot_id WHERE r.user_id = ?
               AND r.status IN ('BOOKED', 'CHECKED_IN')
               ORDER BY r.booking_date, r.slot_id LIMIT 1''', (g.user['id'],),
        ).fetchone()
        return jsonify(counts=counts, next_reservation=dict(current) if current else None)

    @app.post('/api/admin/rooms')
    def create_room():
        data = body()
        name = text(data.get('name'), '自习室名称', 30)
        floor = integer(data.get('floor'), '楼层', maximum=20)
        rows = integer(data.get('grid_rows'), '行数', maximum=8)
        cols = integer(data.get('grid_cols'), '列数', maximum=8)
        description = data.get('description', '')
        if not isinstance(description, str) or len(description) > 120:
            raise Problem('自习室说明不能超过 120 个字符')
        connection = database_connection()
        try:
            with transaction(connection):
                room_id = add_room(connection, name, floor, description.strip(), rows, cols)
                audit(connection, g.user['id'], None, 'ROOM_CREATED', f'Room {room_id}: {name}', now())
        except sqlite3.IntegrityError:
            raise Problem('自习室名称已存在', 409)
        return jsonify(id=room_id, message='自习室及座位已创建'), 201

    @app.post('/api/admin/<kind>/<int:item_id>/availability')
    def availability(kind, item_id):
        if kind not in ('rooms', 'seats'):
            raise Problem('资源类型不存在', 404)
        data = body()
        active = data.get('is_active')
        if not isinstance(active, bool):
            raise Problem('开放状态需要使用布尔值')
        connection = database_connection()
        with transaction(connection):
            changed = connection.execute(f'UPDATE {kind} SET is_active = ? WHERE id = ?', (int(active), item_id))
            if not changed.rowcount:
                raise Problem('资源不存在', 404)
            audit(connection, g.user['id'], None, 'AVAILABILITY_CHANGED', f'{kind}/{item_id} active={active}', now())
        return jsonify(message='开放状态已更新，已有预约可继续签到和使用')

    @app.get('/api/admin/stats')
    def statistics():
        end = now().date()
        start = end - timedelta(days=6)
        connection = database_connection()
        rows = connection.execute(
            '''SELECT booking_date, status, COUNT(*) AS n FROM reservations
               WHERE booking_date BETWEEN ? AND ? GROUP BY booking_date, status''',
            (start.isoformat(), end.isoformat()),
        ).fetchall()
        dates = {(start + timedelta(days=i)).isoformat(): dict(total=0, completed=0, no_show=0) for i in range(7)}
        for row in rows:
            if row['status'] != 'CANCELLED':
                dates[row['booking_date']]['total'] += row['n']
            if row['status'] in ('COMPLETED', 'NO_SHOW'):
                dates[row['booking_date']][row['status'].lower()] += row['n']
        completed = sum(item['completed'] for item in dates.values())
        no_show = sum(item['no_show'] for item in dates.values())
        denominator = completed + no_show
        by_room = [dict(row) for row in connection.execute(
            '''SELECT rm.name, COUNT(r.id) AS bookings FROM rooms rm
               LEFT JOIN seats s ON s.room_id = rm.id LEFT JOIN reservations r ON r.seat_id = s.id
               AND r.booking_date BETWEEN ? AND ? AND r.status != 'CANCELLED'
               GROUP BY rm.id ORDER BY bookings DESC, rm.id''', (start.isoformat(), end.isoformat()),
        )]
        by_slot = [dict(row) for row in connection.execute(
            '''SELECT t.name, COUNT(r.id) AS bookings FROM time_slots t LEFT JOIN reservations r
               ON r.slot_id = t.id AND r.booking_date BETWEEN ? AND ? AND r.status != 'CANCELLED'
               GROUP BY t.id ORDER BY t.id''', (start.isoformat(), end.isoformat()),
        )]
        resources = dict(connection.execute(
            '''SELECT COUNT(s.id) AS total_seats,
               COALESCE(SUM(s.is_active = 1 AND rm.is_active = 1), 0) AS enabled_seats
               FROM seats s JOIN rooms rm ON rm.id = s.room_id''',
        ).fetchone())
        return jsonify(start_date=start.isoformat(), end_date=end.isoformat(),
                       daily=[dict(date=day, **values) for day, values in dates.items()],
                       by_room=by_room, by_slot=by_slot, resources=resources,
                       attendance_rate=round(completed / denominator * 100, 1) if denominator else None,
                       attendance_denominator=denominator,
                       total_bookings=sum(item['total'] for item in dates.values()),
                       students=connection.execute("SELECT COUNT(*) FROM users WHERE role = 'student'").fetchone()[0])

    @app.get('/api/admin/audit')
    def audit_history():
        rows = database_connection().execute(
            '''SELECT a.*, COALESCE(u.display_name, '系统') AS actor_name FROM audit_logs a
               LEFT JOIN users u ON u.id = a.actor_id ORDER BY a.id DESC LIMIT 30'''
        )
        return jsonify(items=[dict(row) for row in rows])

    return app


def maintenance(database, stop_event):
    while not stop_event.wait(30):
        connection = connect(database)
        try:
            refresh_expired(connection, local_now())
        except sqlite3.Error as error:
            print(f'Maintenance deferred: {error}', file=sys.stderr)
        finally:
            connection.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=5003)
    parser.add_argument('--database', type=Path, default=ROOT / 'data' / 'library.db')
    args = parser.parse_args()
    application = create_app(args.database)
    stop = threading.Event()
    threading.Thread(target=maintenance, args=(str(args.database), stop), daemon=True).start()
    try:
        application.run(host='127.0.0.1', port=args.port, debug=False, threaded=True, use_reloader=False)
    finally:
        stop.set()
