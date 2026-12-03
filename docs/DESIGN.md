# 图书馆座位预约系统设计

## 项目目标与用户

系统用于校园图书馆的分时段座位预约。学生可以查看空座并完成预约、签到和结束使用，管理员可以管理自习室、座位和预约，查看使用统计。课程评估围绕关系建模、约束、事务、一致性和查询效率展开。

第一版采用学生与管理员两种角色。时段固定为上午、下午和晚间，各时段互不重叠。系统界面和正常入口均使用后端 API 访问 SQLite 数据库。

## 软件架构

```mermaid
flowchart TB
    Browser[浏览器界面 HTML / CSS / JavaScript]
    API[Flask 路由与身份权限检查 app.py]
    Service[预约规则与事务 services.py]
    Connection[连接与初始化 db.py]
    DB[(SQLite 磁盘数据库)]
    Timer[30 秒维护线程]
    Browser -->|JSON / Cookie / CSRF| API
    API --> Service
    API -->|查询与统计 SQL| Connection
    Service --> Connection
    Connection --> DB
    Timer --> Service
```

前端负责座位图、筛选、操作反馈和响应式布局。路由层校验会话、角色、输入和记录归属。预约服务层负责事务边界、预约冲突、签到与过期规则。数据库层负责外键、唯一性、状态检查和索引。统计接口通过 SQL 聚合生成结果。

技术栈为 Python 3.10+、Flask 3.1.2、Python sqlite3、原生 JavaScript 和 CSS。项目依赖安装在任务目录内。开发与演示在本机回环地址运行，数据库无需另外安装服务。

## ER 图

```mermaid
erDiagram
    USERS ||--o{ RESERVATIONS : creates
    ROOMS ||--o{ SEATS : contains
    SEATS ||--o{ RESERVATIONS : receives
    TIME_SLOTS ||--o{ RESERVATIONS : schedules
    USERS ||--o{ SESSIONS : authenticates
    USERS o|--o{ AUDIT_LOGS : acts
    RESERVATIONS o|--o{ AUDIT_LOGS : records
    USERS {
        integer id PK
        text student_no UK
        text display_name
        text password_hash
        text role
        text created_at
    }
    ROOMS {
        integer id PK
        text name UK
        integer floor
        text description
        integer grid_rows
        integer grid_cols
        integer is_active
    }
    SEATS {
        integer id PK
        integer room_id FK
        text label
        integer row_no
        integer col_no
        integer has_power
        integer near_window
        integer is_active
    }
    TIME_SLOTS {
        integer id PK
        text name UK
        text start_time
        text end_time
    }
    RESERVATIONS {
        integer id PK
        integer user_id FK
        integer seat_id FK
        integer slot_id FK
        text booking_date
        text status
        text created_at
        text checked_in_at
        text finished_at
    }
    SESSIONS {
        text token_hash PK
        integer user_id FK
        text csrf_token
        text expires_at
    }
    AUDIT_LOGS {
        integer id PK
        integer actor_id FK
        integer reservation_id FK
        text action
        text detail
        text created_at
    }
```

每条预约关联一名学生、一个座位和一个时段。学生与座位通过预约记录形成带日期和时段的多对多关系。自动过期事件的操作人为空，资源变更事件的预约编号为空。日志保留事件发生时的说明，并使用外键关联可查询的业务记录。

## 关系模式与规范化

| 表 | 主要候选键 | 主要函数依赖及用途 |
| --- | --- | --- |
| users | id；student_no | 每个候选键决定姓名、密码哈希、角色和创建时间 |
| rooms | id；name | 每个候选键决定楼层、说明、布局和开放状态 |
| seats | id；(room_id, label)；(room_id, row_no, col_no) | 每个候选键决定该座位的属性 |
| time_slots | id；name | 每个候选键决定时段名称和起止时间 |
| reservations | id | id 决定用户、座位、日期、时段、状态与时间记录 |
| sessions | token_hash | 会话摘要决定用户、CSRF 令牌和到期时间 |
| audit_logs | id | 日志编号决定操作人、预约、动作、说明与时间 |

在上述函数依赖和业务规则下，各表满足第三范式。属性使用原子值，各复合候选键均完整决定非主属性。预约记录通过外键取得用户姓名、自习室名称和时段时间，避免将这些可由关联实体决定的属性重复存储在预约表中。

座位的行列布局由管理员创建自习室时确定，标签作为自习室内的唯一标识。第一版不提供时段编辑入口，确保历史预约的时间解释稳定。记录的状态属于业务事实，取消与未签到分别保留其原因和结束时间。

`checked_in_at` 在尚未签到、取消和未签到时可以为空。`finished_at` 在待签到与使用中时可以为空。它们与数值 0、空字符串具有不同含义。

## 约束与索引

| 索引 / 约束 | 业务目的 |
| --- | --- |
| uq_active_seat_slot | 同一座位、日期、时段的有效预约唯一 |
| uq_active_user_slot | 同一用户、日期、时段的有效预约唯一 |
| idx_reservations_user_date | 按用户查询历史和分页 |
| idx_reservations_date_slot_status | 按日期、时段、状态过滤与统计 |
| idx_seats_room_active | 自习室中的开放座位查询 |
| idx_sessions_expiry | 清理过期会话 |
| FOREIGN KEY | 预约、座位、用户、时段与日志引用完整性 |
| CHECK | 角色、状态、开放标志、日期与必要时间字段校验 |

两个有效预约唯一索引只包含 `BOOKED` 和 `CHECKED_IN` 状态，允许已取消、已完成和未签到记录保留在历史中。SQLite 的部分唯一索引可对满足条件的记录实施唯一约束。[SQLite 部分索引文档](https://www.sqlite.org/partialindex.html)

个人历史接口还按时段和编号排序。当前用户日期索引可以先缩小候选记录，执行计划可能进一步执行局部排序。评估文件记录实际执行计划。

## 事务与状态

```mermaid
stateDiagram-v2
    [*] --> BOOKED: 预约成功
    BOOKED --> BOOKED: 同时段换座
    BOOKED --> CHECKED_IN: 在窗口内签到
    BOOKED --> CANCELLED: 学生或管理员取消
    BOOKED --> NO_SHOW: 超过签到截止时间
    CHECKED_IN --> COMPLETED: 主动结束或时段结束
    CANCELLED --> [*]
    NO_SHOW --> [*]
    COMPLETED --> [*]
```

预约写入使用 `BEGIN IMMEDIATE`，在同一事务中检查日期与资源状态、处理已有预约、写入预约和日志。任一步失败都会回滚。数据库部分唯一索引承担最终的冲突约束。多个请求抢同一座位时，成功提交的一条预约占据容量，另一个请求得到冲突响应。SQLite 同时支持多个读取事务，并将写入事务串行化。[SQLite 事务文档](https://www.sqlite.org/lang_transaction.html)

同一用户重试相同座位、日期和时段的有效预约时，返回已有预约编号。取消、签到和完成操作重复请求时，目标状态已经达到即可返回成功。状态转换与日志位于同一个事务，测试覆盖日志写入失败时预约回滚。

预约人可以为待签到的预约更换座位，保留预约编号、日期和时段。服务器在同一事务内校验预约归属、原座位、新座位开放状态与有效预约唯一约束，并记入操作日志。目标座位发生冲突时回滚，原座位继续保留。签到事务同时检查该学生和座位是否仍有其他时段在使用。

后台每 30 秒维护过期状态，每次 API 请求前也进行补处理。正常服务使用真实 UTC+8 时间。隔离测试通过应用配置固定时间，以核对开始前 15 分钟、开始后 30 分钟和时段结束等边界。

## 主要接口

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | /api/meta | 时段、服务器日期和预约范围 |
| POST | /api/register、/api/login、/api/logout | 账号与会话 |
| GET | /api/me | 当前用户与 CSRF 令牌 |
| GET | /api/rooms、/api/seats | 自习室与座位状态 |
| POST | /api/reservations | 创建预约 |
| GET | /api/reservations | 个人预约分页 |
| POST | /api/reservations/{id}/cancel | 取消待签到预约 |
| POST | /api/reservations/{id}/seat | 学生更换同一时段的座位 |
| POST | /api/reservations/{id}/checkin | 学生签到 |
| POST | /api/reservations/{id}/finish | 学生结束使用 |
| GET | /api/summary | 个人预约数量和下一次预约 |
| GET | /api/admin/reservations | 管理员分页查询 |
| POST | /api/admin/rooms | 创建自习室与座位 |
| POST | /api/admin/rooms/{id}/availability | 调整自习室开放状态 |
| POST | /api/admin/seats/{id}/availability | 调整座位开放状态 |
| GET | /api/admin/stats、/api/admin/audit | 使用统计与操作日志 |

写接口使用 JSON。登录后的写请求需要 CSRF 令牌，服务器端验证角色及记录归属。密码使用 Werkzeug 的密码哈希函数保存，会话 Cookie 设置 HttpOnly 与 SameSite，数据库只保存会话令牌的 SHA-256 摘要。SQL 中的外部输入通过参数绑定传入。

## 评估方法与现阶段范围

功能验证覆盖正常流程、竞争请求、取消释放、状态边界、权限、会话、外键和回滚。浏览器验证覆盖注册、预约、签到、结束、取消、管理员操作以及 1440 像素和 390 像素宽度。数据与测试结果保存于 `evaluation`。

性能评估针对 1,000、10,000 和 100,000 条合成历史记录，比较个人历史查询与日期状态聚合的索引效果，保存中位数、P95 和执行计划。执行计划用于核对数据库是否使用了查询索引。[SQLite 执行计划文档](https://www.sqlite.org/eqp.html)

本轮完成本地系统与开发验证，组员资料、课程报告、线上源码仓库和录制视频留待后续。当前固定时段和单机数据库是第一版的实现选择。

## 参考

- 功能框架参考用户提供的座位预约案例，第一版以两种角色和预约流程组织实现。[座位预约案例](https://github.com/ynwynw/seatAppointPublic)
- Flask 的路由、请求、响应和测试客户端用法参考官方文档。[Flask 文档](https://flask.palletsprojects.com/en/stable/)
