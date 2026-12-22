# 后端与数据库 v2 交付实测记录

- 日期：2026-12-22（北京时间）
- 负责人：王俊康
- 分支：`feature/backend`
- 基线：`main` · `5a0c2de`（已核对为当前分支祖先）
- 代码状态：见本分支提交记录；未直接向 `main` 推送。

## 1. 环境与结论边界

- Windows PowerShell；项目虚拟环境 `backend/.venv`；Python `3.13.7`。任务书建议 3.12，本项目镜像仍固定 Python 3.12；本次未在 3.13 上发现与功能相关的差异。
- 依赖来自仓库 `backend/requirements.txt`；SQLAlchemy `2.1.10`、FastAPI `0.168.3`、PyMySQL `1.2.4`。
- 默认 `APP_MODE=mock` 保持兼容。新增文件 SQLite 模式用于本机事务、重启和并发自动验收；新增 `APP_MODE=mysql` 代码路径、迁移与 Compose 配置。
- **本机没有 Docker CLI/守护进程、已安装的 MySQL 服务或可用 WSL Linux 发行版。** 为完成真实引擎复验，本次从 Oracle 官方下载链接取得 MySQL Community Server 8.4.3 Windows 便携包，在临时目录独立初始化并启动真实 `mysqld`；验证后正常关闭并清理。Docker 构建、Compose 运行态与 Nginx 实际代理仍不能在本机执行，下文第 3 节逐项列出未执行项。

## 2. 已执行结果

### 2.1 契约与原基线回归

```powershell
backend/.venv/Scripts/python -B docs/contracts/check_examples.py
backend/.venv/Scripts/python -B -m pytest backend/tests -q -p no:cacheprovider
```

实际结果：

```text
OK: 30 operations, 36 models, 3 streams, 4 edge cases
35 passed, 1 warning in 5.39s
```

35 项由原 29 项内存基线回归和新增 6 项持久后端验收组成。唯一警告是上游 Starlette 对 TestClient/httpx 的弃用提示，不影响测试结果。公共 OpenAPI 的成功响应结构未改动，新增的 `messages.filters` 是数据库内部列。

### 2.2 持久后端端到端

```powershell
backend/.venv/Scripts/python -B -m pytest backend/tests/test_persistent.py -q -p no:cacheprovider
```

实际结果：

```text
6 passed, 1 warning in 2.65s
```

每个成功的 HTTP 响应都按仓库 `docs/contracts/openapi.json` 校验；SSE 逐帧校验 `delta`、`sources`、`done`。用例走真实 FastAPI 路由、SQLAlchemy 事务、文件数据库、私有附件目录，不是直接调用字典。

| 用例 | 实际操作与观察 | 结果 |
|---|---|---|
| 30 个 HTTP 操作 | 注册、登录、我、库增删查、附件上传/失败重试/删除、会话增查、两轮 SSE、聊天导入/列表/上下文、分析、建议、报告增查/列表/下载、待办增查改 | 通过 |
| 重启恢复 | 关闭整个应用，以同一文件和签名密钥创建新实例；旧 bearer token、账号、库、附件、原消息、历史、报告、待办均可读，重启后还能重新解析原附件 | 通过 |
| 筛选范围持久化 | 带 `source_id + sender` 的 SSE 当轮只输出张老师证据；数据库两条消息的 `filters` 均保存该对象，前两轮保持 `NULL`；对外 Message 仍严格符合原契约 | 通过 |
| MySQL 未筛选问答回归 | `JSON(none_as_null=True)` 把 `None` 写成 SQL NULL；实际数据库断言 `filters IS NULL` 对 user/assistant 两条均成立，区分于 JSON 文本字面量 `null` | 通过 |
| A1 导入与坏行 | 粘贴/文件等价路径、同群重复 409；坏日期返回含“第 6 行”的 422；坏批次后文档和消息均为空；合法导入 5 条 | 通过（SQLite） |
| A2 隔离 | 第二账号创建同名知识库；用第一账号的库、来源、文档、会话、报告下载和待办 ID 读取/修改均 404；第二账号自己的同名库与同名群可独立导入 5 条 | 通过（SQLite） |
| A6 确认 | 相同 `request_id` 同内容重放返回原待办；改标题 409；两个等价时区的不同字符串、亚毫秒字符串按 UTC + 毫秒规范化后视为同一业务内容 | 通过（SQLite） |
| A6 并发 | 4 个独立应用实例并发提交同一确认；只产生一个 `reminder_id` 和一条库记录，响应分别为一次 201、其余 200/重放结果 | 通过（SQLite 写事务） |
| A7 提醒 | 已读后仍为 pending 且仍到期；完成/取消后不再到期提示；过期时间改变清空已读；旧版本更新 409；重启后仍可补查 | 通过（SQLite） |
| 索引失败与恢复 | 首次注入 `INDEX_UNAVAILABLE` 后状态 failed、没有可检索消息；重试复用同一组分块 ID 后 ready 且 5 条可读；模拟遗留 indexing，在启动恢复中标为 `INTERRUPTED` 并允许再次重试 | 通过 |
| A9 删除 | 删除聊天批次后不可召回；AI 历史与含聊天来源的 Markdown 替换为脱敏失效提示；既有待办保留且 `source_missing=true`；拿旧证据重新确认返回 `EVIDENCE_EXPIRED`；新独立群仍可导入 | 通过（SQLite） |

### 2.3 真实 MySQL 8.4.3 迁移与业务验证

`mysqld.exe --version` 实际输出 `Ver 8.4.3 for Win64 on x86_64 (MySQL Community Server - GPL)`，不是 SQLite 模拟。使用同一官方二进制执行：

```powershell
backend/.venv/Scripts/python -B backend/migrations/verify.py `
  --mysqld "<临时目录>/mysql-8.4.3-winx64/bin/mysqld.exe" `
  --temp-dir "<临时目录>"
```

实际输出：

```text
fresh OK 101
upgrade OK 101
ORM 11
```

随后另建空库执行 `schema.sql`，实际创建 11 张表；以 `APP_MODE=mysql` 启动真实 Uvicorn，并通过 HTTP 完成以下验证：

1. 未传 `filters` 的普通本地问答：`POST /api/chat/stream` 返回 200 且含 `event: done`，`GET /api/chat/conversations/{id}/messages` 返回 2 条。直接查询 MySQL 得到两条 `filters IS NULL = 1`、`JSON_TYPE(filters) = NULL`，原始错误约束不再触发。
2. 导入课程群样例：`POST /chat-imports` 返回 202，后台处理到 `ready`，5 条原消息可读；带 `source_id + sender` 的追问 SSE 只输出张老师证据。MySQL 中该轮两条消息均为 `JSON_TYPE(filters) = 'OBJECT'`。
3. 以同 `request_id` 确认待办：首次 201，重放 200，改标题 409；数据库只有一条确认记录。
4. 第二账号读取第一账号知识库返回 404。
5. 正常关闭并重新启动 Uvicorn，仍连接同一 `mysqld`；重新登录后未筛选历史 2 条、筛选历史 2 条、原消息 5 条、待办 1 条均可读。
6. 正常关闭 Uvicorn 与 `mysqld`（日志为 `Normal shutdown` / `Shutdown complete`），删除本次临时服务、数据库文件和附件目录；没有运行产物进入仓库。

本机没有 Docker CLI/守护进程，WSL 也只有未安装发行版的入口，因此该节是“真实 MySQL 8.4 + 真实 Uvicorn”验证，不冒充 Docker 运行态。

### 2.4 真正独立的 Uvicorn 进程重启（SQLite）

使用 `APP_MODE=sqlite` 文件库和单独存储目录，在隐藏终端实际启动 Uvicorn，而不是 TestClient：

1. 第一次进程：`POST /api/auth/register` → 201，`POST /api/auth/login` → 200，`POST /api/kbs` → 201；返回测试知识库 ID `9b8767bc-a023-4808-ae26-e9b292fa2bd1`。
2. 向进程发送正常关闭，观察到 `Application shutdown complete`。
3. 以同一数据库、密钥和存储目录启动第二个进程；重新登录后 `GET /api/kbs` → 200，仍只有同名知识库且 ID 完全相同。
4. 关闭第二个进程并删除本次临时数据库与日志；它们是运行产物，不进入提交。

该记录只证明文件 SQLite 模式可以在真实进程退出后恢复；不代替 MySQL 部署复验。

### 2.5 配置静态检查

使用 PyYAML 读取原 `compose.yaml` 与新增 `compose.mysql.yaml`，服务清单分别解析为 `backend, frontend` 和 `mysql, backend, frontend`；`git diff --check` 无输出。该检查只验证 YAML 可解析，不等价于 `docker compose config` 的插值与 schema 校验。

## 3. 仍需由接收人/部署环境复验

以下项目当前为 **未执行 / 待复验**，不能据上文宣告通过：

| 项目 | 复验命令或步骤 | 通过条件 |
|---|---|---|
| InnoDB 并发与删除回归 | 在 MySQL 8.4 对同一组 A6/A7/A9 场景运行并发压测 | 并发确认只落一行、版本冲突无覆盖、删除后来源失效与引用屏蔽均通过 |
| Compose 展开/构建 | 安装 Docker 后执行部署文档第 2 节 `config --quiet`、`up -d --build`、`ps` | 三服务健康，MySQL 初始化 schema，后端和前端可达 |
| Nginx SSE | 经 Compose 的 8080 调用带 filters 的 `/api/chat/stream` | 增量事件到达不被代理整段缓冲；超时内完成 |
| 私有卷重启 | `docker compose ... restart backend`，必要时 `down` 后重新 `up`（不带 `-v`） | 数据保留，附件仍可解析，原令牌/重新登录可用 |
| 真实模型/向量后端 | 由组长提供密钥及适配器，通过 `create_app(..., rag_factory=...)` 注入 | 授权消息才发送；索引失败可重试；超时 503/SSE error 不创建待办 |

## 4. 交付与回退

- 代码与文档均在 `feature/backend`，按 `docs/deployment-mysql.md` 打包为可复现整合。
- 空库只需 `schema.sql`；已有 v2 只增执行一次 `003_message_filters.sql`。不自动迁移生产库。
- 新列可空且不影响旧应用读取，代码回退无需删列；数据卷不随普通 `down` 删除，禁止用 `down -v` 作为回退步骤。
- 上游 GitHub 推送/PR 状态以实际提交后的远端结果为准；若本机凭据不可用，保留完整本地提交供组长 cherry-pick/合并，不向 `main` 直推。
