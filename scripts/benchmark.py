"""Reproduce warm-cache SELECT timings on isolated synthetic SQLite data."""

import json
import platform
import sqlite3
import statistics
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'vendor'))
from db import add_room, connect

QUERIES = {
    'student_history': (
        '''SELECT r.id, r.booking_date, r.status, s.label, rm.name
           FROM reservations r JOIN seats s ON s.id=r.seat_id JOIN rooms rm ON rm.id=s.room_id
           WHERE r.user_id = ? ORDER BY r.booking_date DESC, r.slot_id DESC, r.id DESC LIMIT 12''',
        (731,),
    ),
    'daily_status_count': (
        '''SELECT status, COUNT(*) FROM reservations
           WHERE booking_date = ? AND slot_id = ? GROUP BY status''',
        ('2025-12-31', 2),
    ),
}


def measure(connection, sql, params, stage):
    for _ in range(5):
        connection.execute(sql, params).fetchall()
    durations = []
    for _ in range(31):
        started = perf_counter_ns()
        result = connection.execute(sql, params).fetchall()
        durations.append((perf_counter_ns() - started) / 1_000_000)
    plan = [row[3] for row in connection.execute('EXPLAIN QUERY PLAN ' + sql + f' -- {stage}', params)]
    return dict(median_ms=round(statistics.median(durations), 5),
                p95_ms=round(sorted(durations)[29], 5), rows=len(result), query_plan=plan), [tuple(row) for row in result]


def synthetic_record(index):
    day = (date(2025, 12, 31) - timedelta(days=index // 210)).isoformat()
    slot_id = index % 3 + 1
    start_hour, end_hour = {1: (8, 12), 2: (12, 17), 3: (17, 22)}[slot_id]
    return (index % 1000 + 1, index % 70 + 1, slot_id, day, 'COMPLETED',
            f'{day} 07:00:00', f'{day} {start_hour:02}:05:00', f'{day} {end_hour:02}:00:00')


def benchmark(size, directory):
    connection = connect(Path(directory) / f'benchmark-{size}.db')
    try:
        connection.executescript((ROOT / 'sql' / 'schema.sql').read_text(encoding='utf-8'))
        connection.execute('BEGIN IMMEDIATE')
        connection.executemany(
            'INSERT INTO users(id,student_no,display_name,password_hash,created_at) VALUES (?,?,?,?,?)',
            [(i, f'bench{i}', f'Student {i}', 'benchmark-only', '2025-01-01 00:00:00') for i in range(1, 1001)],
        )
        add_room(connection, 'Benchmark A', 1, 'Synthetic', 5, 6)
        add_room(connection, 'Benchmark B', 2, 'Synthetic', 4, 6)
        add_room(connection, 'Benchmark C', 3, 'Synthetic', 4, 4)
        connection.executemany(
            'INSERT INTO time_slots VALUES (?,?,?,?)',
            [(1, 'AM', '08:00', '12:00'), (2, 'PM', '12:00', '17:00'), (3, 'Evening', '17:00', '22:00')],
        )
        connection.executemany(
            '''INSERT INTO reservations(user_id,seat_id,slot_id,booking_date,status,created_at,checked_in_at,finished_at)
               VALUES (?,?,?,?,?,?,?,?)''',
            (synthetic_record(index) for index in range(size)),
        )
        connection.commit()
        # Unique business-rule indexes remain in both variants.
        connection.execute('DROP INDEX idx_reservations_user_date')
        connection.execute('DROP INDEX idx_reservations_date_slot_status')
        connection.execute('ANALYZE')
        before = {name: measure(connection, sql, params, 'before') for name, (sql, params) in QUERIES.items()}
        connection.execute('CREATE INDEX idx_reservations_user_date ON reservations(user_id, booking_date DESC, id DESC)')
        connection.execute('CREATE INDEX idx_reservations_date_slot_status ON reservations(booking_date, slot_id, status)')
        connection.execute('ANALYZE')
        results = []
        for name, (sql, params) in QUERIES.items():
            after, rows = measure(connection, sql, params, 'after')
            previous, expected_rows = before[name]
            assert rows == expected_rows, f'Query output changed: {name}'
            results.append(dict(records=size, query=name, before=previous, after=after,
                                speedup=round(previous['median_ms'] / max(after['median_ms'], 0.000001), 2)))
        return results
    finally:
        connection.close()


if __name__ == '__main__':
    (ROOT / '_work').mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / '_work', prefix='benchmark-') as folder:
        results = [row for size in (1000, 10000, 100000) for row in benchmark(size, folder)]
    report = dict(generated_at=datetime.now().isoformat(timespec='seconds'), python=platform.python_version(),
                  sqlite=sqlite3.sqlite_version, platform=platform.platform(),
                  method='Synthetic completed history; 5 warmups and 31 runs; median and nearest-rank p95; unique indexes retained; identical result assertion; isolated databases',
                  limitations='Warm-cache local SELECT timings exclude HTTP, network, write contention and deployment effects. Two reader workloads do not establish production scalability.',
                  results=results)
    (ROOT / 'evaluation').mkdir(exist_ok=True)
    (ROOT / 'evaluation' / 'benchmark.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    lines = [
        '# 系统开发验证与查询评估', '',
        f'性能测量时间为 {report["generated_at"]}。', '',
        f'环境为 Python {report["python"]}，SQLite {report["sqlite"]}，{report["platform"]}。', '',
        '## 查询索引评估', '',
        '使用独立合成数据库，每项预热 5 次后计时 31 次，表中展示中位数。'
        '两组保留业务唯一索引，只切换用户日期索引与日期时段状态索引，逐项核对查询结果一致。', '',
        '| 历史记录数 | 查询 | 添加前 ms | 添加后 ms | 倍数 | 添加后 P95 ms |',
        '| --- | --- | --- | --- | --- | --- |',
    ]
    labels = {'student_history': '个人历史', 'daily_status_count': '日期时段状态统计'}
    for result in results:
        lines.append(f'| {result["records"]:,} | {labels[result["query"]]} | '
                     f'{result["before"]["median_ms"]:.5f} | {result["after"]["median_ms"]:.5f} | '
                     f'{result["speedup"]:.2f} | {result["after"]["p95_ms"]:.5f} |')
    lines.extend(['', '测量范围为本机热缓存 SELECT 查询。HTTP、网络、写入竞争和正式部署需要各自的评估。', '',
                  '## 执行计划', ''])
    for result in results[-2:]:
        lines.extend([f'### {labels[result["query"]]}，100,000 条记录', '',
                      '添加查询索引前的计划如下。', '', '```text',
                      *result['before']['query_plan'], '```', '',
                      '添加查询索引后的计划如下。', '', '```text',
                      *result['after']['query_plan'], '```', ''])
    lines.extend(['## 功能与浏览器验证', '',
                  '当前功能验证结果见 `verification.json`，覆盖 HTTP 权限、时间边界、容量释放、并发抢座、'
                  '同用户竞争、事务回滚、会话和外键。', '',
                  '浏览器结果见 `browser.json`，覆盖注册登录、预约签到结束、取消、管理员操作与手机布局。'
                  '截图位于项目 `_work/browser`。', '',
                  '重新验证可运行 `scripts/verify.py`、`scripts/browser_verify.cjs` 与 `scripts/benchmark.py`。'])
    (ROOT / 'evaluation' / 'RESULTS.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    for row in results:
        print(f"{row['records']:>6} {row['query']:<20} {row['before']['median_ms']:.5f} -> {row['after']['median_ms']:.5f} ms ({row['speedup']}x)")
