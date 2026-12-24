# 持久后端部署与回退（MySQL 8.4）

本文对应 `feature/backend`。默认 `APP_MODE=mock` 保持原样；持久后端新增 `mysql` 与仅用于本机自动化验证的 `sqlite` 两种模式。所有持久写入都经过同一套 SQLAlchemy 事务代码，MySQL 部署不使用 `create_all`。

## 1. 运行模式

| `APP_MODE` | 数据库 | 用途 | 重启后的数据 |
|---|---|---|---|
| `mock` | 无 | 原有单进程演示，默认值 | 清空 |
| `sqlite` | 文件 SQLite | 后端自动验收、单人离线复验 | 保留 |
| `mysql` | MySQL 8.4+ | 正式持久后端 | 保留 |

持久模式启动时必须提供 `DATABASE_URL` 和至少 32 字节的随机 `SESSION_SECRET`。令牌是带到期时间和 HMAC 签名的 bearer token，服务重启后只要密钥不变仍可验证；它不在浏览器保存密码。轮换 `SESSION_SECRET` 会使全部旧令牌立即失效，用户重新登录即可。

`STORAGE_DIR` 是普通附件原始字节的私有目录，默认 `backend/var/storage`。数据库不保存聊天记录以外的上传原件；备份或迁移时必须把 MySQL 与 `STORAGE_DIR` 作为一组处理。聊天原消息、分块、映射、待办、AI 对话与报告均在数据库中。

## 2. 空库首次部署

要求 Docker Engine 与 Compose v2；本机无需安装 Python、MySQL 或 Node。默认编排使用离线确定性检索，不安装真实 RAG 的可选依赖。

```powershell
Copy-Item .env.mysql.example .env.mysql
```

编辑被忽略的 `.env.mysql`，为 `MYSQL_PASSWORD`、`MYSQL_ROOT_PASSWORD`、`SESSION_SECRET` 分别填入独立随机值。建议密码使用 24 字节随机数的十六进制表示，避免连接串转义问题：

```powershell
$bytes = [byte[]]::new(24)
[System.Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
[Convert]::ToHexString($bytes).ToLowerInvariant()
```

生成三次，不要复用。先只检查展开后的配置，确认没有报缺少变量：

```powershell
docker compose --env-file .env.mysql -f compose.mysql.yaml config --quiet
docker compose --env-file .env.mysql -f compose.mysql.yaml up -d --build
docker compose --env-file .env.mysql -f compose.mysql.yaml ps
```

MySQL 容器的首次空卷会执行 `docs/contracts/schema.sql`（已包含 003 的 `messages.filters`）。`mysql-data` 只挂内部网络；`attachment-data` 只挂后端；浏览器只访问绑定 `127.0.0.1:${WEB_PORT}` 的 Nginx。Nginx 对 `/api/` 关闭请求/响应缓冲并保留 180 秒读取超时，SSE 不会整段缓冲。

打开 `http://127.0.0.1:8080`，用合成账号完成注册、创建库、导入、确认、重启后端后再登录验证。后端健康检查请求静态 OpenAPI，不返回数据库或密钥；真正的数据库可用性由启动校验与业务请求验证。

### 2.1 可选接入真实 RAG

真实模型不在默认镜像中静默启用。先准备三项外部资源：

1. 可被后端容器访问的 Milvus。默认 `MILVUS_URI=http://host.docker.internal:19530` 表示宿主机上已运行的 Milvus；若使用同一 Docker 网络中的服务名，改成实际地址和集合名。
2. 已授权的本地 `BAAI/bge-reranker-base` 目录，含 `config.json` 与权重，把 `.env.mysql` 的 `RERANKER_DIR` 指向该宿主机目录，容器内只读挂到 `/models`。
3. 独立并行云密钥、兼容 OpenAI 的地址及 Embedding/DeepSeek 模型名。不要写进 Compose、README 或 Git。

在私有的 `.env.mysql` 中至少设置：

```dotenv
RAG_MODE=real
INSTALL_RAG=1
MILVUS_URI=http://host.docker.internal:19530
MILVUS_COLLECTION=campus_messages_real_v1
RERANKER_DIR=C:/private-models/bge-reranker-base
PARATERA_API_KEY=replace-with-private-key
PARATERA_BASE_URL=replace-with-openai-compatible-base-url
EMBEDDING_MODEL=GLM-Embedding-3
DEEPSEEK_MODEL=DeepSeek-V4.1-Flash
```

`INSTALL_RAG=1` 会让镜像在构建时安装 `backend/app/rag/requirements.txt`，体积和构建时间都会明显增加；设为 `0` 时仍只有基础依赖。修改依赖或真实开关后要重新 `up -d --build`。首次启动还会校验 Milvus 集合结构并加载 CPU 重排模型，应等待后端健康后再打开页面；`GET /api/kbs` 的 `X-RAG-Mode` 应为 `real`。

真实模式在导入时调用 Embedding 并写入向量，问答时调用查询嵌入、重排与流式生成，因此需要付费授权。Milvus、本地模型或云端任一项不可用时，启动或业务请求必须显式失败，不能伪装成已使用真实模型；修复后对失败批次执行重试。具体验收步骤、费用边界与故障表现见 [真实检索与问答](real-rag.md)。

## 3. 数据库迁移

只选与实际库相符的一条路径，先停写并备份，不要叠加执行：

| 现状 | 操作 |
|---|---|
| 空库 | 首次启动由 `schema.sql` 一次建 11 张表，不再执行 001/002/003 |
| 已有原七表 v1 | 不要重跑 `001_v1.sql`；对照其结构确认基线，停写备份后在副本依次执行 `002_chat.sql` 与 `003_message_filters.sql` |
| 已有 v2（无 `filters`） | 停写备份，在副本执行一次 `backend/migrations/003_message_filters.sql`；校验后切连接 |
| 已含 `filters` | 不重复执行任何建表或升级脚本 |

在 MySQL 主机上执行迁移时显式选择专用库并固定 UTC，例如：

```powershell
Get-Content backend/migrations/003_message_filters.sql -Raw -Encoding UTF8 |
  mysql --default-character-set=utf8mb4 -u root -p msks
```

003 只增加可空 JSON 列及对象类型检查，不回填、不删除旧 AI 消息。后端启动会反射 11 张表并核对全部应用所需列；缺表、缺列或版本不符会拒绝启动，不会自动改生产库。

## 4. 异步状态与恢复

`POST /chat-imports` 和 `POST /documents` 在事务内保存批次、原文与原消息后才返回 `202 pending`，后台线程再执行解析/索引；`POST /documents/{doc_id}/retry` 同理。只有 `documents.status=ready` 的消息、分块和映射会进入列表、检索、证据校验或报告。

后台失败会保存为 `failed` 及脱敏的 `error_code/error_message`；重试复用原批次、原消息和稳定分块 ID。进程退出后启动时把遗留的 `pending/parsing/indexing` 标为 `failed + INTERRUPTED`，调用者明确看到失败并决定重试，不会把半批数据当成功结果。该恢复步骤与单后端进程部署匹配；若以后扩展多 worker，应先将索引任务迁移到带租约的独立队列。

## 5. 备份、升级与回退

升级代码前同时备份数据库卷与附件卷，并记录当前镜像/提交。命名卷前缀来自 Compose 项目名 `msks-mysql`。不要在仍运行时只复制其中一个。

```powershell
docker compose --env-file .env.mysql -f compose.mysql.yaml stop frontend backend
docker compose --env-file .env.mysql -f compose.mysql.yaml exec -T mysql sh -c 'exec mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" --single-transaction --routines --triggers "$MYSQL_DATABASE"' > backup.sql
```

随后按组织使用的卷备份方式保存 `msks-mysql_attachment-data`。恢复时先恢复 MySQL 与附件卷，再启动同一提交的镜像；升级 003 后旧应用可以忽略新增可空列，因此代码回退不必删列。不要用 `down -v` 回退，它会删除私有数据卷。若已产生不兼容的新写入，应先停写、保存增量并评估恢复点。

常规停止保留数据：

```powershell
docker compose --env-file .env.mysql -f compose.mysql.yaml down
```

## 6. 无 Docker 的本机持久复验

以下命令只用于自动验收，不把 SQLite 宣称为 MySQL 等价部署。使用文件数据库和独立临时存储目录：

```powershell
$env:APP_MODE = "sqlite"
$env:DATABASE_URL = "sqlite+pysqlite:///./backend/var/backend-qa.db"
$env:SESSION_SECRET = "<至少 32 字节随机值>"
$env:STORAGE_DIR = "./backend/var/storage"
backend/.venv/Scripts/python -B -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

停止并重新运行同一条 uvicorn 命令，再登录即可看到之前的测试库和数据。该模式要求文件数据库，不允许 `:memory:`，因为内存库不能证明重启持久性。SQLite 仅适合单实例验证；正式并发与部署使用 MySQL 配置。

## 7. 服务装配与已验证边界

`create_app(settings=..., rag_factory=...)` 可注入实现现有 `RAG` 协议的对象。持久模式的 `RAG_MODE=mock` 仍由数据库授权范围驱动确定性本地检索；`RAG_MODE=real` 由 `RagRuntime` 在生命周期内显式装配 Milvus、并行云模型和共享 CPU 重排器，失败时关闭资源并拒绝启动，不回退到本地模拟。自定义向量或模型适配器仍须遵守 `ChatReader.select/candidates`，在确认和报告读取时重新检查来源。

仓库的离线生命周期测试用替身证明真实工厂、共享连接、授权检索、稳定分块重试、向量删除与错误脱敏；真实付费模型和 Nginx/Docker 运行态必须按 `docs/real-rag.md` 与上面的独立环境清单复验。没有密钥的本机结果不能冒充模型准确率或真实部署。
