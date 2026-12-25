# 校园工作空间部署与数据恢复

默认部署适用于桌面端单机使用。项目入口为 [campus.cmd](../campus.cmd)，命令实现见 [campus.ps1](../campus.ps1)。测试范围见[第八步验收记录](qa/stage-8-deployment.md)。

## 1. 运行模式

| `APP_MODE` | 数据库 | 用途 | 重启后的数据 |
|---|---|---|---|
| `mock` | 无 | 原有单进程演示，默认值 | 清空 |
| `sqlite` | 文件 SQLite | 后端自动验收、单人离线复验 | 保留 |
| `mysql` | MySQL 8.4+ | 正式持久后端 | 保留 |

持久模式启动时必须提供 `DATABASE_URL` 和至少 32 字节的随机 `SESSION_SECRET`。令牌是带到期时间和 HMAC 签名的 bearer token，服务重启后只要密钥不变仍可验证；它不在浏览器保存密码。轮换 `SESSION_SECRET` 会使全部旧令牌立即失效，用户重新登录即可。

`STORAGE_DIR` 是普通附件原始字节的私有目录，默认 `backend/var/storage`。数据库不保存聊天记录以外的上传原件；备份或迁移时必须把 MySQL 与 `STORAGE_DIR` 作为一组处理。聊天原消息、分块、映射、待办、AI 对话与报告均在数据库中。

## 2. 首次部署

### Windows 桌面端

1. 启动 Docker Desktop，确认已切换至 Linux 容器。首次构建需访问 Docker Hub、PyPI 和 npm。本机无需另装 Python、MySQL 或 Node。
2. 将完整交付包解压到独立目录。双击根目录的 `campus.cmd`，服务就绪后会打开浏览器。也可以在该目录打开 PowerShell，执行下方命令。
3. 首次启动生成独立随机密码和会话密钥，保存在本机 `.env.mysql`。已有配置会保留。如果项目卷已存在而配置丢失，请找回原文件。
4. 看到 `Ready at` 后打开 [校园工作空间](http://127.0.0.1:8080/)，输入用户名和密码，点“注册并进入”。创建知识库和群聊，导入 [自制消息](../tests/chat-demo.txt)。进入智能问答选择群聊，输入“总结群聊，列出任务并整理成待办”。手动确认后才会创建待办。
5. 正常停止后再启动，使用原账号登录，检查历史消息和待办。默认使用 MySQL 持久化，`RAG_MODE=mock` 只表示使用规则和模拟检索，不产生云端模型费用。

| 用途 | 在项目根目录执行 |
|---|---|
| 首次启动或代码更新 | `.\campus.cmd start` |
| 查看服务和健康状态 | `.\campus.cmd status` |
| 停止并保留数据 | `.\campus.cmd stop` |
| 使用已有镜像重启 | `.\campus.cmd start -NoBuild` |

首次如需改端口，先运行 `.\campus.cmd init -Port 8090`，之后执行 `.\campus.cmd start`。已有配置请修改 `WEB_PORT` 再启动。Shell 中的同名环境变量优先于配置文件。请单独保管配置，切勿把它与项目一起发送。已有卷的密码应在数据库内同步更改，单改文件不会改库内密码。

默认 Compose 项目 `msks-mysql` 仅通过 Nginx 向本机发布一个端口。后端、数据库均在私有网络。Nginx 保留 SSE 非缓冲代理，后端容器重建后会重新解析服务地址。MySQL 空卷首次自动执行 `docs/contracts/schema.sql`，建立 11 张业务表，使用 UTC 和 utf8mb4。MySQL 用应用账号检查待办表，后端启动核对全部表和字段。[健康检查](http://127.0.0.1:8080/healthz) 检查数据库可读性及附件目录权限，不调用模型。前端还会检查首页和代理。

### 其他平台手工部署

使用 Docker Compose v2 或更高版本。将 `.env.mysql.example` 复制为 `.env.mysql`，分别把数据库密码、管理员密码和会话密钥替换成独立随机值。可分别运行 `openssl rand -hex 32` 生成。不要直接使用模板值。

```sh
docker compose --env-file .env.mysql -f compose.mysql.yaml config --quiet
docker compose --env-file .env.mysql -f compose.mysql.yaml up -d --build --wait --wait-timeout 300
docker compose --env-file .env.mysql -f compose.mysql.yaml ps
```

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
RERANKER_DIR=F:/private-models/bge-reranker-base
PARATERA_API_KEY=replace-with-private-key
PARATERA_BASE_URL=replace-with-openai-compatible-base-url
EMBEDDING_MODEL=GLM-Embedding-3
DEEPSEEK_MODEL=DeepSeek-V4.1-Flash
```

`INSTALL_RAG=1` 会让镜像在构建时安装 `backend/app/rag/requirements.txt`，体积和构建时间都会明显增加；设为 `0` 时仍只有基础依赖。修改依赖或真实开关后要重新 `up -d --build`。容器采用 CPU 重排，不需要 GPU。首次启动还会校验 Milvus 集合结构并加载 CPU 重排模型，应等待后端健康后再打开页面；`GET /api/kbs` 的 `X-RAG-Mode` 应为 `real`。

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

## 5. 备份和恢复

等待导入任务结束，并请用户暂停写入。运行备份会短暂停止网页和后端，完成后恢复运行。请选择尚不存在的目录。

```powershell
.\campus.cmd backup -BackupDir ".\backups\before-update"
```

保存 `data.sql`、`attachments.tar.gz` 和 `SHA256SUMS`。SQL 保存业务数据，附件包保存原始文件，校验清单用于发现文件损坏。备份含私有消息及账号数据，应限制访问并与代码包分开保管。保留同版本源码与独立保管的私有配置。

**恢复到新实例**　仅从可信来源、相同数据库结构的备份恢复。指定新的项目名、私有配置文件和空闲端口。以下命令不会覆盖 8080 上的原部署。

```powershell
.\campus.cmd restore -ProjectName campus-check -EnvFile .env.check -Port 8090 -BackupDir ".\backups\before-update"
.\campus.cmd status -ProjectName campus-check -EnvFile .env.check
```

脚本拒绝向已有项目卷恢复。新实例建表后会核对校验清单、确认表及附件目录为空，再导入 SQL 和附件并恢复访问权限。在 [恢复实例](http://127.0.0.1:8090/) 用原账号登录，检查消息、待办、问答和附件。验收后执行 `.\campus.cmd stop -ProjectName campus-check -EnvFile .env.check`。若恢复中断，保留原实例，排查后换新项目名重试。切换前请核对备份时间之后的新增数据。不要用删除卷的方式回退。

**真实检索模式**　该备份不含 Milvus、私有配置和模型权重。请在停止业务写入期间另外对 Milvus 集合做一致性备份，直至两份备份完成再开放访问。恢复副本应连接独立恢复的集合，核对模型和向量维度。不要让多个可写实例共用集合。规则模式的存量数据不会因切换模式而自动生成向量索引。

### 常见问题

| 现象 | 检查方式 |
|---|---|
| 无法连接 Docker | 等 `docker version` 同时显示客户端和服务端信息 |
| 端口被占用 | 更改私有配置中的 `WEB_PORT` 并重启 |
| 初始化失败或网页返回 503 | 检查下方日志，确认建表完整、卷可写、连接配置和初始化一致 |
| 原账号和数据不见了 | 检查项目名和端口，避免误开内存演示或恢复副本 |
| 镜像下载失败 | 检查网络后重新执行 `start`，保留现有数据卷 |

```powershell
docker compose --env-file .env.mysql -f compose.mysql.yaml logs --tail 60 mysql backend frontend
```

分享日志前请脱敏。不要分享展开后的 Compose 配置或容器环境变量。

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

本次 Docker、Nginx、MySQL 与可选真实检索镜像的验证范围见[部署验收记录](qa/stage-8-deployment.md)。如需验证模型回答质量，请使用[真实检索操作说明](real-rag.md)和独立授权的测试资料。
