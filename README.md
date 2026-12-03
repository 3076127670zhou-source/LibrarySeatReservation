# 栖阅 · 图书馆座位预约系统

校园图书馆座位预约与使用管理系统。学生可按日期、自习室和时段查座、预约、换座、签到及结束使用。管理员可维护座位开放状态、查询预约与审计记录，并查看最近 7 天的使用统计。项目面向数据库应用开发课程 Track 1，使用 Flask、SQLite 和原生 HTML、CSS、JavaScript。

## English quick start

**Project team** · ZHOU Runlan and WANG Weixuan.

Run the commands below from the repository root or from the `LibrarySeatReservation` folder in the Canvas ZIP. The ZIP also contains the project report. The video is a separate Canvas attachment. [Source repository](https://github.com/3076127670zhou-source/LibrarySeatReservation)

This Track 1 project lets students reserve, change, check in to and release library seats. The administrator can manage resources, search bookings and inspect usage. The interface is in Chinese.

1. Use Python 3.10 or later. On Windows, run `Start.bat`. For manual startup, run `python -m pip install -r requirements.txt` in a virtual environment, then `python app.py`.
2. Open <http://127.0.0.1:5003>. Sign in as `student01` or `admin` using `Study2026!`. The first launch creates an SQLite database with synthetic demonstration records.
3. Run `python scripts/verify.py` for backend checks and `python scripts/benchmark.py` to regenerate the index comparison. Browser test setup is in Section 4 below. [Schema](sql/schema.sql) · [Sample queries](sql/sample_queries.sql) · [Benchmark data](evaluation/benchmark.json)

## 1. 在新电脑上启动

### Windows 一键启动

1. 将源码解压到任意可写目录。
2. 安装 Python 3.10 或以上并加入 PATH。项目在 Windows 上用 Python 3.12 验证。安装依赖的首次启动需要网络。
3. 双击 `Start.bat`。脚本安装所需依赖并启动后台服务，服务就绪后打开默认浏览器。
4. 如果浏览器没有自动打开，访问 <http://127.0.0.1:5003>。双击 `Stop.bat` 可停止后台服务。

### 手动启动

在项目根目录打开 PowerShell，运行以下命令。显式调用虚拟环境中的 Python，可以复用同一个解释器安装和运行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

前台运行时用 Ctrl+C 退出。macOS 或 Linux 可用 `python3 -m venv .venv` 创建环境，将上述 Python 路径替换为 `.venv/bin/python`。本次发布验证在 Windows 上进行。

如果 5003 被占用，手动运行 `.\.venv\Scripts\python.exe app.py --port 5005`，或用 PowerShell 命令 `powershell -ExecutionPolicy Bypass -File .\Start.ps1 -Port 5005 -OpenBrowser` 启动后台服务。访问 <http://127.0.0.1:5005>。执行 `.\Stop.bat -Port 5005` 可停止这个后台服务。

| 角色 | 演示账号 | 演示密码 |
| --- | --- | --- |
| 学生 | `student01` | `Study2026!` |
| 第二位学生 | `student02` | `Study2026!` |
| 管理员 | `admin` | `Study2026!` |

首次运行时，程序创建 `data/library.db`，并填充 5 个学生账号、1 个管理员账号、3 间自习室、70 个座位和以启动日期为基准的模拟预约。历史数据用于展示功能和统计。源代码包可单独运行，数据库由程序生成。使用相同数据库再次启动会继续保留账号和预约。

## 2. 功能走查

| 功能 | 操作与预期结果 |
| --- | --- |
| 查座 | 选日期、时段和自习室。座位图区分空座、他人预约、本人预约和暂停座位。勾选电源或靠窗条件可缩小选择范围。 |
| 预约 | 选空位并确认。打开「我的预约」，检查日期、时段和座位。两个学生在同一日期和时段选择同一座位时，只能有一人预约成功。 |
| 换座 | 在待签到记录上点「换座」。选择同一日期和时段的空位，可以跨自习室。成功后保留原预约编号并释放原座位。目标冲突时保留原预约。 |
| 取消 | 在待签到记录上点「取消」，核对预约后选择保留或确认取消。取消后原座位可重新预约。 |
| 签到与结束 | 在开放窗口内点「签到」，随后点「结束使用」。逾期未签到和时段结束分别触发自动状态更新。 |
| 管理 | 管理员可按日期、状态、学号、姓名或自习室查找预约，可取消待签到预约。新增房间时按行列生成座位。可暂停及恢复房间或座位。 |
| 统计与日志 | 查看最近 7 天预约量、不同自习室和时段的分布、签到率，以及预约、换座和资源变更操作。 |

开放时段为 08:00–12:00、12:00–17:00 和 17:00–22:00，按北京时间 UTC+8 计算。可预约今天至未来 7 天。预约截止为时段开始后 30 分钟。签到窗口为开始前 15 分钟至开始后 30 分钟，若同一座位或学生上一时段仍在使用，须等该次使用结束。

统计按预约日期聚合，预约量排除已取消记录。已结束预约签到率的分母为已完成与未签到的记录数，分母为零时显示「—」。暂停资源会限制新预约及换入，已有预约仍可签到与结束使用。

## 3. 架构和源码目录

```text
LibrarySeatReservation/
  app.py                    Flask 路由、会话、权限和统计查询
  services.py               预约、换座、签到、过期及数据库事务
  db.py                     SQLite 连接、建库、座位及演示数据生成
  requirements.txt          Python 运行依赖
  Start.bat / Start.ps1     Windows 启动和就绪检查
  Stop.bat                  Windows 停止后台服务
  sql/
    schema.sql              7 张表、约束和索引
    sample_queries.sql      查询与 EXPLAIN QUERY PLAN 示例
  templates/index.html      页面结构
  static/                  样式、座位图交互和 API 调用
  scripts/
    verify.py              后端与 SQLite 功能测试
    benchmark.py           合成数据、性能计时和查询计划
    browser_server.py      固定签到时间的独立演示/测试服务
    browser_verify.cjs      Playwright 全流程回归
  docs/                    架构、ER 图和演示流程
  evaluation/              测试及测量结果
```

浏览器向 Flask 传送 JSON。路由验证会话、角色和请求，预约服务执行事务，SQLite 保存业务数据。数据库由用户、自习室、座位、固定时段、预约、会话和审计日志组成。预约通过外键取得用户、自习室和时段信息。两条部分唯一索引限制有效预约，分别约束座位和用户在同一日期时段的容量。事务同时处理变更和审计日志。[设计与 ER 图](docs/DESIGN.md) · [建表 SQL](sql/schema.sql)

### 主要 API

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/meta` | 服务器日期、预约日期上限和时段 |
| `POST /api/register`、`POST /api/login`、`POST /api/logout` | 注册、登录、退出 |
| `GET /api/me` | 当前用户身份和 CSRF 令牌 |
| `GET /api/rooms`、`GET /api/seats` | 按日期、时段和房间查询可用性 |
| `GET /api/reservations`、`POST /api/reservations` | 个人预约分页、创建预约 |
| `POST /api/reservations/{id}/seat` | 保留日期和时段并更换座位 |
| `POST /api/reservations/{id}/cancel`、`/checkin`、`/finish` | 取消、签到、结束使用 |
| `GET /api/admin/reservations`、`/api/admin/stats`、`/api/admin/audit` | 管理查询、统计、审计 |
| `POST /api/admin/rooms`、`POST /api/admin/{rooms或seats}/{id}/availability` | 创建房间及座位、更新开放状态 |

登录后的写请求发送 JSON，并在 `X-CSRF-Token` 请求头携带由 `/api/me` 返回的令牌。业务冲突示例包括重复预约、时段交接冲突、新座位刚被占用，这些请求返回 HTTP 409。

## 4. 复现测试与评估

在项目根目录用与运行系统相同的 Python 执行下列命令。测试及性能脚本使用 `_work` 下的独立数据库。命令会更新对应的 `evaluation` 结果。

```powershell
.\.venv\Scripts\python.exe scripts/verify.py
.\.venv\Scripts\python.exe scripts/benchmark.py
```

- **后端测试**覆盖成功预约、取消释放、事务回滚、跨时段签到、外键、权限、会话和两个连接争抢一个座位。[结果](evaluation/verification.json)
- **浏览器测试**覆盖学生和管理员路径，以及 1440×1050 和 390×844 布局。需要 Node.js、Playwright 和 Edge。在项目根目录运行 `npm install --prefix _work/browser-tools --no-package-lock playwright`，然后执行以下命令。测试占用本机端口 5004，截图保存于 `_work/browser`。[结果](evaluation/browser.json)
- **索引评估**在同一批 1,000、10,000 和 100,000 条合成历史记录上对比两种查询。每项预热 5 次、计时 31 次，核对结果一致，并记录中位数、P95 和执行计划。两组均保留预约唯一约束。测量的是本机预热后的 SQLite 读取。[评估摘要](evaluation/RESULTS.md) · [完整数据](evaluation/benchmark.json)

```powershell
$env:PLAYWRIGHT_MODULE = (Resolve-Path _work/browser-tools/node_modules/playwright).Path
$env:PYTHON_EXECUTABLE = (Resolve-Path .venv/Scripts/python.exe).Path
node scripts/browser_verify.cjs
```

## 5. 数据迁移与排错

| 情况 | 处理方法 |
| --- | --- |
| 网页无法打开 | 先运行 `Start.bat`。查看 `_work/server-5003.err.log`。若改用其他端口，在地址栏使用对应端口。 |
| Python 找不到或依赖安装失败 | 在终端检查 `python --version`。确认解释器已加入 PATH，并可连通 Python 包索引。 |
| 需要全新演示数据 | 关闭服务，将 `data` 目录改名备份，再启动系统以生成独立新库。 |
| 保留现有记录并迁移 | 先停止服务，再复制整个 `data` 目录到目标项目。该目录涉及本机账号和预约，源码仓库应保持只含代码和合成结果。 |
| 多台设备使用同一套预约 | 设备需连接同一台后端。当前课程演示监听本机回环地址，每台独立运行的电脑使用各自数据库。 |

## 6. 课程交付

- 向 Canvas 提交 `DSC5003-Canvas-Submission.zip`。解压后，顶层是英文报告 PDF 和源码目录 `LibrarySeatReservation/`。
- 源码目录包含前后端代码、数据库架构、样例 SQL、数据生成与测试脚本、实验记录及运行说明。
- 5–8 分钟演示视频由 WANG Weixuan 录制，作为同一 Canvas 作业的单独附件上传。[演示流程](docs/DEMO.md)

## 参考资料

- 图书馆座位预约系统的功能参考。[seatAppointPublic](https://github.com/ynwynw/seatAppointPublic)
- Flask 路由、请求和测试客户端。[Flask 文档](https://flask.palletsprojects.com/en/stable/)
- SQLite 部分索引、事务、WAL 与执行计划。[部分索引](https://www.sqlite.org/partialindex.html) · [事务](https://www.sqlite.org/lang_transaction.html) · [WAL](https://www.sqlite.org/wal.html) · [执行计划](https://www.sqlite.org/eqp.html)
