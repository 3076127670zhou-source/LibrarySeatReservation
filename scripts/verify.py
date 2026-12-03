"""Run focused integrity, concurrency and HTTP regression checks in isolation."""

import json
import sqlite3
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'vendor'))

from app import create_app
from db import add_room, connect, timestamp
from services import Problem, create_reservation
from werkzeug.security import generate_password_hash

NOW = datetime(2030, 1, 15, 11, 50)
PASSWORD = 'Verify2026!'
PASSWORD_HASH = generate_password_hash(PASSWORD, method='pbkdf2:sha256:1000')


class ReservationChecks(unittest.TestCase):
    def setUp(self):
        (ROOT / '_work').mkdir(exist_ok=True)
        self.folder = tempfile.TemporaryDirectory(dir=ROOT / '_work', prefix='verify-')
        self.path = Path(self.folder.name) / 'checks.db'
        self.app = create_app(self.path, seed=False)
        self.app.config.update(TESTING=True, TEST_NOW=NOW)
        connection = connect(self.path)
        connection.executemany(
            'INSERT INTO users(id, student_no, display_name, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?, ?)',
            [(1, 'admin', 'Admin', PASSWORD_HASH, 'admin', timestamp(NOW)),
             (2, 'student01', 'Student One', PASSWORD_HASH, 'student', timestamp(NOW)),
             (3, 'student02', 'Student Two', PASSWORD_HASH, 'student', timestamp(NOW))],
        )
        add_room(connection, 'Reading Room', 2, 'Test room', 2, 3)
        connection.close()
        self.student, self.csrf = self.login('student01')

    def tearDown(self):
        self.folder.cleanup()

    def login(self, account):
        client = self.app.test_client()
        response = client.post('/api/login', json=dict(student_no=account, password=PASSWORD))
        self.assertEqual(response.status_code, 200)
        return client, client.get('/api/me').json['csrf_token']

    def post(self, path, data=None, client=None, csrf=None):
        return (client or self.student).post(path, json=data or {}, headers={'X-CSRF-Token': csrf or self.csrf})

    def reserve(self, seat=1, client=None, csrf=None, day='2030-01-15', slot=2):
        return self.post('/api/reservations', dict(seat_id=seat, slot_id=slot, booking_date=day), client, csrf)

    def test_full_booking_checkin_finish_and_retries(self):
        booking = self.reserve()
        self.assertEqual(booking.status_code, 201)
        reservation_id = booking.json['id']
        self.assertEqual(self.reserve().json['id'], reservation_id)
        self.assertEqual(self.reserve().status_code, 200)
        for action in ('checkin', 'checkin', 'finish', 'finish'):
            self.assertEqual(self.post(f'/api/reservations/{reservation_id}/{action}').status_code, 200)
        items = self.student.get('/api/reservations').json['items']
        self.assertEqual(items[0]['status'], 'COMPLETED')
        self.assertEqual(self.student.get('/api/summary').json['counts']['active'], 0)

    def test_seat_conflict_and_user_conflict(self):
        self.assertEqual(self.reserve().status_code, 201)
        second, csrf = self.login('student02')
        self.assertEqual(self.reserve(client=second, csrf=csrf).status_code, 409)
        self.assertEqual(self.reserve(seat=2).status_code, 409)

    def test_early_checkin_respects_previous_slot_seat_use(self):
        self.app.config['TEST_NOW'] = NOW.replace(hour=8, minute=0)
        previous = self.reserve(slot=1).json['id']
        self.assertEqual(self.post(f'/api/reservations/{previous}/checkin').status_code, 200)
        other, csrf = self.login('student02')
        upcoming = self.reserve(client=other, csrf=csrf).json['id']

        self.app.config['TEST_NOW'] = NOW
        path = f'/api/reservations/{upcoming}/checkin'
        self.assertEqual(self.post(path, client=other, csrf=csrf).status_code, 409)
        self.assertEqual(other.get('/api/reservations').json['items'][0]['status'], 'BOOKED')
        self.app.config['TEST_NOW'] = NOW.replace(hour=12, minute=0)
        self.assertEqual(self.post(path, client=other, csrf=csrf).status_code, 200)

    def test_early_checkin_respects_previous_slot_user_use(self):
        self.app.config['TEST_NOW'] = NOW.replace(hour=8, minute=0)
        previous = self.reserve(slot=1).json['id']
        self.assertEqual(self.post(f'/api/reservations/{previous}/checkin').status_code, 200)
        upcoming = self.reserve(seat=2).json['id']

        self.app.config['TEST_NOW'] = NOW
        path = f'/api/reservations/{upcoming}/checkin'
        self.assertEqual(self.post(path).status_code, 409)
        self.assertEqual(self.post(f'/api/reservations/{previous}/finish').status_code, 200)
        self.assertEqual(self.post(path).status_code, 200)

    def test_change_seat_releases_original_and_preserves_booking(self):
        booking_id = self.reserve().json['id']
        path = f'/api/reservations/{booking_id}/seat'
        data = {'old_seat_id': 1, 'seat_id': 2}
        self.assertEqual(self.post(path, data).status_code, 200)
        self.assertEqual(self.post(path, data).status_code, 200)
        record, = self.student.get('/api/reservations').json['items']
        self.assertEqual((record['id'], record['seat_id'], record['status']), (booking_id, 2, 'BOOKED'))
        self.assertEqual((record['booking_date'], record['slot_id']), ('2030-01-15', 2))
        self.assertEqual(self.post(path, {'old_seat_id': 1, 'seat_id': 3}).status_code, 409)
        other, csrf = self.login('student02')
        self.assertEqual(self.reserve(seat=2, client=other, csrf=csrf).status_code, 409)
        self.assertEqual(self.reserve(seat=1, client=other, csrf=csrf).status_code, 201)
        admin, _ = self.login('admin')
        logged = [item for item in admin.get('/api/admin/audit').json['items']
                  if item['reservation_id'] == booking_id and item['action'] == 'SEAT_CHANGED']
        self.assertEqual(len(logged), 1)

    def test_occupied_or_paused_target_preserves_original_seat(self):
        booking_id = self.reserve().json['id']
        other, csrf = self.login('student02')
        self.assertEqual(self.reserve(seat=2, client=other, csrf=csrf).status_code, 201)
        admin, admin_csrf = self.login('admin')
        self.post('/api/admin/seats/3/availability', {'is_active': False}, admin, admin_csrf)
        for target in (2, 3, 999):
            with self.subTest(target=target):
                response = self.post(f'/api/reservations/{booking_id}/seat', {'old_seat_id': 1, 'seat_id': target})
                self.assertEqual(response.status_code, 409)
                self.assertEqual(self.student.get('/api/reservations').json['items'][0]['seat_id'], 1)

    def test_change_seat_permissions_and_inactive_booking(self):
        booking_id = self.reserve().json['id']
        path = f'/api/reservations/{booking_id}/seat'
        data = {'old_seat_id': 1, 'seat_id': 2}
        other, csrf = self.login('student02')
        self.assertEqual(self.post(path, data, other, csrf).status_code, 404)
        admin, csrf = self.login('admin')
        self.assertEqual(self.post(path, data, admin, csrf).status_code, 403)
        self.assertEqual(self.post(f'/api/reservations/{booking_id}/checkin').status_code, 200)
        self.assertEqual(self.post(path, data).status_code, 409)

    def test_concurrent_change_seat_and_reserve_have_one_winner(self):
        booking_id = self.reserve().json['id']
        other, csrf = self.login('student02')
        barrier = threading.Barrier(2)

        def move():
            barrier.wait()
            return self.post(f'/api/reservations/{booking_id}/seat', {'old_seat_id': 1, 'seat_id': 2}).status_code

        def claim():
            barrier.wait()
            return self.reserve(seat=2, client=other, csrf=csrf).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            moving = pool.submit(move)
            claiming = pool.submit(claim)
            result = (moving.result(), claiming.result())
        self.assertIn(result, ((200, 409), (409, 201)))
        self.assertEqual(self.student.get('/api/reservations').json['items'][0]['seat_id'],
                         2 if result[0] == 200 else 1)

    def test_cancel_releases_capacity_and_preserves_history(self):
        reservation_id = self.reserve().json['id']
        for _ in range(2):
            self.assertEqual(self.post(f'/api/reservations/{reservation_id}/cancel').status_code, 200)
        other, csrf = self.login('student02')
        self.assertEqual(self.reserve(client=other, csrf=csrf).status_code, 201)
        self.assertEqual(self.student.get('/api/reservations').json['items'][0]['status'], 'CANCELLED')

    def test_owner_and_admin_permissions(self):
        reservation_id = self.reserve().json['id']
        other, csrf = self.login('student02')
        self.assertEqual(self.post(f'/api/reservations/{reservation_id}/cancel', client=other, csrf=csrf).status_code, 403)
        self.assertEqual(other.get('/api/admin/stats').status_code, 403)
        admin, admin_csrf = self.login('admin')
        self.assertEqual(self.post(f'/api/reservations/{reservation_id}/cancel', client=admin, csrf=admin_csrf).status_code, 200)
        self.assertEqual(self.reserve(client=admin, csrf=admin_csrf).status_code, 403)

    def test_authentication_csrf_origin_and_cookie(self):
        self.assertEqual(self.app.test_client().get('/api/seats').status_code, 401)
        self.assertEqual(self.student.post('/api/logout', json={}).status_code, 403)
        self.assertEqual(self.student.post('/api/logout', json={}, headers={'X-CSRF-Token': self.csrf, 'Origin': 'https://example.org'}).status_code, 403)
        self.assertEqual(self.student.post('/api/login', data='x').status_code, 415)
        self.assertTrue(self.student.get_cookie('library_session').http_only)
        self.assertEqual(self.post('/api/logout').status_code, 200)
        self.assertEqual(self.student.get('/api/me').status_code, 401)

    def test_registration_ignores_role_and_escapes_stored_content(self):
        outsider = self.app.test_client()
        data = dict(student_no='newstudent', display_name='<img onerror=alert(1)>', password=PASSWORD, role='admin')
        self.assertEqual(outsider.post('/api/register', json=data).status_code, 201)
        self.assertEqual(outsider.post('/api/register', json=data).status_code, 409)
        outsider.post('/api/login', json=dict(student_no='newstudent', password=PASSWORD))
        self.assertEqual(outsider.get('/api/me').json['user']['role'], 'student')

    def test_invalid_fields_horizon_and_elapsed_slot(self):
        for day in ('2029-12-31', '2030-01-23', 'bad', '20300115', '2030-02-30'):
            with self.subTest(day=day):
                self.assertEqual(self.reserve(day=day).status_code, 400)
        for seat in (-1, True, '1.5', None):
            with self.subTest(seat=seat):
                self.assertEqual(self.reserve(seat=seat).status_code, 400)
        self.assertEqual(self.reserve(slot=1).status_code, 400)
        self.assertEqual(self.reserve(slot=999).status_code, 400)
        self.assertEqual(self.student.get('/api/rooms?slot_id=999').status_code, 400)
        self.assertEqual(self.student.get('/api/reservations?page=0').status_code, 400)

    def test_early_checkin_is_rejected(self):
        reservation_id = self.reserve(day='2030-01-16').json['id']
        self.assertEqual(self.post(f'/api/reservations/{reservation_id}/checkin').status_code, 409)

    def test_checkin_boundary_and_late_no_show(self):
        reservation_id = self.reserve().json['id']
        self.app.config['TEST_NOW'] = NOW.replace(hour=12, minute=30)
        self.assertEqual(self.post(f'/api/reservations/{reservation_id}/checkin').status_code, 200)
        self.app.config['TEST_NOW'] = NOW.replace(hour=17, minute=0)
        self.assertEqual(self.student.get('/api/reservations').json['items'][0]['status'], 'COMPLETED')

    def test_no_show_transition_and_audit_are_idempotent(self):
        reservation_id = self.reserve().json['id']
        self.app.config['TEST_NOW'] = NOW.replace(hour=12, minute=30, second=1)
        for _ in range(2):
            self.assertEqual(self.student.get('/api/reservations').json['items'][0]['status'], 'NO_SHOW')
        connection = connect(self.path)
        count = connection.execute("SELECT COUNT(*) FROM audit_logs WHERE reservation_id=? AND action='NO_SHOW'", (reservation_id,)).fetchone()[0]
        connection.close()
        self.assertEqual(count, 1)

    def test_paused_resources_keep_existing_booking_usable(self):
        reservation_id = self.reserve().json['id']
        admin, csrf = self.login('admin')
        self.assertEqual(self.post('/api/admin/seats/1/availability', {'is_active': False}, admin, csrf).status_code, 200)
        self.assertEqual(self.post('/api/admin/rooms/1/availability', {'is_active': False}, admin, csrf).status_code, 200)
        self.assertEqual(self.reserve(seat=2).status_code, 409)
        self.assertEqual(self.post(f'/api/reservations/{reservation_id}/checkin').status_code, 200)
        self.assertEqual(self.student.get('/api/rooms').json['rooms'][0]['available_seats'], 0)

    def test_admin_room_creation_and_validation(self):
        admin, csrf = self.login('admin')
        data = dict(name='New room', floor=3, grid_rows=3, grid_cols=4, description='Quiet')
        response = self.post('/api/admin/rooms', data, admin, csrf)
        self.assertEqual(response.status_code, 201)
        room_id = response.json['id']
        seats = admin.get(f'/api/seats?room_id={room_id}').json['seats']
        self.assertEqual(len(seats), 12)
        self.assertEqual(self.post('/api/admin/rooms', data, admin, csrf).status_code, 409)
        data['grid_cols'] = 9
        self.assertEqual(self.post('/api/admin/rooms', data, admin, csrf).status_code, 400)

    def test_attendance_denominator_and_zero(self):
        admin, _ = self.login('admin')
        self.assertIsNone(admin.get('/api/admin/stats').json['attendance_rate'])
        booking = self.reserve().json['id']
        self.post(f'/api/reservations/{booking}/checkin')
        self.post(f'/api/reservations/{booking}/finish')
        stats = admin.get('/api/admin/stats').json
        self.assertEqual(stats['attendance_rate'], 100.0)
        self.assertEqual(stats['attendance_denominator'], 1)

    def test_concurrent_same_seat_has_one_winner(self):
        barrier = threading.Barrier(2)

        def attempt(user_id):
            connection = connect(self.path)
            try:
                barrier.wait()
                try:
                    create_reservation(connection, user_id, 1, 2, '2030-01-15', NOW)
                    return 'created'
                except Problem as error:
                    return error.status
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, (2, 3)))
        self.assertCountEqual(results, ['created', 409])

    def test_concurrent_same_user_has_one_winner(self):
        barrier = threading.Barrier(2)

        def attempt(seat_id):
            connection = connect(self.path)
            try:
                barrier.wait()
                try:
                    create_reservation(connection, 2, seat_id, 2, '2030-01-15', NOW)
                    return 'created'
                except Problem as error:
                    return error.status
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, (1, 2)))
        self.assertCountEqual(results, ['created', 409])

    def test_concurrent_http_requests_have_one_winner(self):
        first, first_csrf = self.login('student01')
        second, second_csrf = self.login('student02')
        barrier = threading.Barrier(2)

        def attempt(client_and_csrf):
            client, csrf = client_and_csrf
            barrier.wait()
            response = client.post('/api/reservations', json={
                'seat_id': 1, 'slot_id': 2, 'booking_date': '2030-01-15',
            }, headers={'X-CSRF-Token': csrf})
            return response.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, [(first, first_csrf), (second, second_csrf)]))
        self.assertCountEqual(results, [201, 409])

    def test_rollback_when_audit_write_fails(self):
        connection = connect(self.path)
        connection.execute("CREATE TRIGGER fail_audit BEFORE INSERT ON audit_logs BEGIN SELECT RAISE(ABORT, 'forced audit failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            create_reservation(connection, 2, 1, 2, '2030-01-15', NOW)
        self.assertEqual(connection.execute('SELECT COUNT(*) FROM reservations').fetchone()[0], 0)
        connection.close()

    def test_sql_constraints_and_foreign_key_integrity(self):
        self.reserve()
        connection = connect(self.path)
        with self.assertRaises(sqlite3.IntegrityError):
            connection.execute("INSERT INTO reservations(user_id, seat_id, slot_id, booking_date, created_at) VALUES (3,1,2,'2030-01-15','2030-01-15 11:50:00')")
        with self.assertRaises(sqlite3.IntegrityError):
            connection.execute("INSERT INTO reservations(user_id, seat_id, slot_id, booking_date, created_at) VALUES (999,2,2,'2030-01-15','2030-01-15 11:50:00')")
        self.assertEqual(connection.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
        self.assertEqual(connection.execute('PRAGMA foreign_key_check').fetchall(), [])
        connection.close()

    def test_sessions_persist_across_app_restart_and_expire(self):
        restarted = create_app(self.path, seed=False)
        restarted.config['TEST_NOW'] = NOW
        client = restarted.test_client()
        client.set_cookie('library_session', self.student.get_cookie('library_session').value)
        self.assertEqual(client.get('/api/me').status_code, 200)
        restarted.config['TEST_NOW'] = NOW + timedelta(hours=9)
        self.assertEqual(client.get('/api/me').status_code, 401)


if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ReservationChecks)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    output = ROOT / 'evaluation'
    output.mkdir(exist_ok=True)
    report = dict(tests=result.testsRun, failures=len(result.failures), errors=len(result.errors),
                  passed=result.wasSuccessful(), generated_at=datetime.now().isoformat(timespec='seconds'),
                  scope='Isolated Flask HTTP, SQLite integrity, transaction rollback and two-connection concurrency')
    (output / 'verification.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    sys.exit(0 if result.wasSuccessful() else 1)
