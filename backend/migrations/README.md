# MySQL 迁移与 SQLAlchemy 模型

目标为 MySQL 8.4+、InnoDB、utf8mb4、严格模式。连接时统一设置 UTC。本次隔离验证使用 MySQL 9.6。默认 mock 不连接数据库。

| 当前状态 | 操作 |
|---|---|
| 空库 | 先选择专用数据库，仅执行 [schema.sql](../../docs/contracts/schema.sql) 一次 |
| 已有原版七表 | 对照 [001_v1.sql](001_v1.sql) 核对结构，停写并备份，在副本依次执行 [002_chat.sql](002_chat.sql)、[003_message_filters.sql](003_message_filters.sql) |
| 已有 v2，但 `messages` 尚无 `filters` | 停写备份，在副本执行一次 [003_message_filters.sql](003_message_filters.sql) |
| 已是最新 v2（`messages.filters` 已存在） | 不重复执行以上脚本。后续变更另起迁移编号 |

升级前用 `SHOW INDEX FROM documents` 确认原唯一索引名为 `kb_id` 且列为 `kb_id,sha256`。有自定义改动时先比对差异。升级先为原附件填充 `dedup_scope='file'`，再切换唯一约束。聊天写入必须同时填写 `source_id` 和相等的 `dedup_scope`。报告记录可选来源和时间边界，读取时仍要复查归属。已有 AI 消息原样保留。

MySQL DDL 会隐式提交。先在新库恢复备份再升级，验证通过后切换连接。失败时保留失败库排查，将连接切回未变更的旧库并恢复旧版程序。产生新写入后先停写并导出增量，不能直接切回或删除新表。没有自动降级脚本。

`003_message_filters.sql` 为 AI 对话消息增加可空 `filters JSON`，保存一轮问答授权的会话、发送人和时间范围。它不改变对外 `Message` 响应结构；旧消息保持 `NULL`。部署、备份、回退与 Compose 步骤见 [MySQL 持久后端部署](../docs/deployment-mysql.md)。

## 模型入口

在实际持久化适配器启动时调用 [prepare_models(engine)](../app/db/models.py)，SQLAlchemy 根据已迁移的库反射 11 张表。启动时只绑定一个库。禁止用 `create_all` 替代迁移。连接池、事务、权限检查和持久化仓储由后端成员接入。

待办确认的 `request_hash` 存原始确认业务字段的 SHA-256 十六进制摘要。补齐空负责人和地点，时间转 UTC，保留证据顺序，去除确认提示位和请求编号，按键排序、紧凑 UTF-8 JSON 编码。更新待办不修改该摘要。按用户和请求编号判断重复，按旧版本号做条件更新。整库删除先移除映射，再删除原消息及分块、批次、来源和待办，最后清理其余父表。

## 隔离验证

在仓库根目录用测试机的 mysqld 可执行文件和可写临时目录运行下列命令。脚本只启动随机本机端口、临时数据目录的独立实例，不使用现有服务的配置或账号。测试后关闭该实例并释放临时目录。

```powershell
backend/.venv/Scripts/python -B backend/migrations/verify.py --mysqld "C:\Program Files\MySQL\MySQL Server 9.6\bin\mysqld.exe" --temp-dir "F:\Codex\huancun"
```

通过条件包括两种建库路径的字段清单相同、旧附件保留、同文不同群可导入、同群重复拒绝、跨用户和跨批次关联拒绝、重复确认和时间倒置拒绝，以及 11 个 ORM 映射可加载。
