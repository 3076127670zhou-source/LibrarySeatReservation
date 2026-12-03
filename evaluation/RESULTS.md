# 系统开发验证与查询评估

性能测量时间为 2026-12-01T18:32:58。

环境为 Python 3.12.14，SQLite 3.53.1，Windows-11-10.0.26300-SP0。

## 查询索引评估

使用独立合成数据库，每项预热 5 次后计时 31 次，表中展示中位数。两组保留业务唯一索引，只切换用户日期索引与日期时段状态索引，逐项核对查询结果一致。

| 历史记录数 | 查询 | 添加前 ms | 添加后 ms | 倍数 | 添加后 P95 ms |
| --- | --- | --- | --- | --- | --- |
| 1,000 | 个人历史 | 0.07880 | 0.06120 | 1.29 | 0.09270 |
| 1,000 | 日期时段状态统计 | 0.15620 | 0.06460 | 2.42 | 0.07900 |
| 10,000 | 个人历史 | 0.22660 | 0.07230 | 3.13 | 0.12100 |
| 10,000 | 日期时段状态统计 | 0.28800 | 0.06090 | 4.73 | 0.06730 |
| 100,000 | 个人历史 | 11.28010 | 0.08090 | 139.43 | 0.15590 |
| 100,000 | 日期时段状态统计 | 12.06550 | 0.06180 | 195.23 | 0.10280 |

测量范围为本机热缓存 SELECT 查询。HTTP、网络、写入竞争和正式部署需要各自的评估。

## 执行计划

### 个人历史，100,000 条记录

添加查询索引前的计划如下。

```text
SCAN r
SEARCH s USING INTEGER PRIMARY KEY (rowid=?)
SEARCH rm USING INTEGER PRIMARY KEY (rowid=?)
USE TEMP B-TREE FOR ORDER BY
```

添加查询索引后的计划如下。

```text
SEARCH r USING INDEX idx_reservations_user_date (user_id=?)
SEARCH s USING INTEGER PRIMARY KEY (rowid=?)
SEARCH rm USING INTEGER PRIMARY KEY (rowid=?)
USE TEMP B-TREE FOR LAST 2 TERMS OF ORDER BY
```

### 日期时段状态统计，100,000 条记录

添加查询索引前的计划如下。

```text
SCAN reservations
USE TEMP B-TREE FOR GROUP BY
```

添加查询索引后的计划如下。

```text
SEARCH reservations USING COVERING INDEX idx_reservations_date_slot_status (booking_date=? AND slot_id=?)
```

## 功能与浏览器验证

当前功能验证结果见 `verification.json`，覆盖 HTTP 权限、时间边界、容量释放、并发抢座、同用户竞争、事务回滚、会话和外键。

浏览器结果见 `browser.json`，覆盖注册登录、预约签到结束、取消、管理员操作与手机布局。截图位于项目 `_work/browser`。

重新验证可运行 `scripts/verify.py`、`scripts/browser_verify.cjs` 与 `scripts/benchmark.py`。
