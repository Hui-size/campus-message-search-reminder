# 真实检索与问答

真实模式调用前请阅读[智能处理授权范围和客户端请求头](assistant.md#智能处理授权)。缺少授权的模型请求会返回 403。


## 运行模式

默认 `RAG_MODE=mock`，不调用外部模型。真实问答使用 `RAG_MODE=real`，要求 `APP_MODE=sqlite` 或 `mysql`。每个应用进程共享连接与本机 CPU 重排权重，每次请求单独绑定当前账号和知识库。课堂演示建议只启动一个后端进程。

导入时，聊天块和附件正文会发给云端 Embedding 服务。检索时发送查询，生成时发送问题、筛选后的证据、来源信息与最多三轮同范围历史。提取待办时会发送勾选的原消息，聊天摘要和报告会发送筛选范围内的消息、发送人、北京时间及报告主题，普通资料报告发送检索到的摘录与主题。只导入获授权的脱敏材料。调用可能产生费用。网页中“本地”表示只查所选资料，真实模式仍会调用云模型。示例联网来源在真实模式下禁用。

## 首次配置

在仓库根目录使用 PowerShell。已配置好本机环境的用户直接跳到下一节。

```powershell
backend/.venv/Scripts/python -m pip install -r backend/requirements.txt -r backend/app/rag/requirements.txt
backend/.venv/Scripts/python backend/app/media_setup.py
backend/.venv/Scripts/python -m pip check
backend/.venv/Scripts/python -c "import secrets; print(secrets.token_hex(32))"
```

参考根目录的 `.env.example` 新建私有的 `.env.real`，不要覆盖已有配置或提交该文件。把上面生成的随机值填入 `SESSION_SECRET`。

```dotenv
APP_MODE=sqlite
DATABASE_URL=sqlite+pysqlite:///backend/rag-local.sqlite
SESSION_SECRET=
STORAGE_DIR=backend/var/storage
RAG_MODE=real
MILVUS_URI=http://127.0.0.1:19530
MILVUS_COLLECTION=campus_messages_real_v1
RERANKER_PATH=BAAI/bge-reranker-base
OMP_NUM_THREADS=2
MKL_NUM_THREADS=2
PARATERA_API_KEY=
PARATERA_BASE_URL=
EMBEDDING_MODEL=GLM-Embedding-3
DEEPSEEK_MODEL=DeepSeek-V4.1-Flash
```

- 填写并行云密钥和兼容 OpenAI 的服务地址。也可用 `RAG_ENV` 指向已有私有文件，从中读取上面最后四个变量，非空环境变量优先。Windows 路径建议用正斜杠，包含空格时加双引号。
- `RERANKER_PATH` 指向已下载的 BGE 目录或本机已缓存的模型名。只读取本地权重。Embedding 输出必须为 2048 维。
- 同一套数据库、附件目录和向量集合应配套使用。切换模型或环境应使用独立集合。旧模拟库的 ready 状态不代表已有向量，启动时不会自动把历史数据发往云端。首次验证请在新库导入样例。MySQL 用户先按 [MySQL 部署说明](deployment-mysql.md) 初始化表结构，改用对应连接串。

## 本机启动

如果使用 MySQL 与 Compose 部署，可按 [MySQL 部署说明的可选真实 RAG 步骤](deployment-mysql.md#21-可选接入真实-rag) 设置 `RAG_MODE=real`、`INSTALL_RAG=1`、模型只读挂载和容器可访问的 `MILVUS_URI`。下面的命令是 SQLite 本机直连方式。

先启动 Docker Desktop。若已有名为下列名称的 Milvus 容器，在根目录执行以下命令。使用其他实例时只需要确认地址可访问。

```powershell
docker start milvus-etcd milvus-minio milvus-standalone
docker ps
```

等 Milvus 就绪，启动后端。首次载入 CPU 模型可能需要一段时间，等到出现 `Application startup complete`。

```powershell
backend/.venv/Scripts/python -B -m uvicorn app.main:app --app-dir backend --env-file .env.real --host 127.0.0.1 --port 8000
```

另开一个 PowerShell 窗口，在仓库根目录启动前端。

```powershell
Set-Location frontend
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

打开 [网页](http://127.0.0.1:5173)，注册或登录后新建知识库。确认顶部显示“智能处理 · 尚未授权”。点击“授权智能处理”，阅读数据发送范围并同意后，确认状态变为“已授权”。如果没有提示，请先核对后端环境、端口及 `GET /api/kbs` 返回的 `X-RAG-Mode`。停止前后端分别按 Ctrl+C。

## 验收

1. 在消息中心创建课程群，导入 [课程群样例](../tests/chat-demo.txt)。5 条原消息应写入 2 条向量。
2. 在问答页选择课程群，问“老师让蓝组交的那个文件，最后什么时候交，交到哪？” 核对 12 月 28 日 18:00、学习通、PDF 和原消息引用。点击改期引用检查高亮。
3. 追问“后来改到几点？” 再筛选张老师、结束时间 12 月 22 日零点。只应使用改期前的资料。
4. 选择普通附件，确认不会召回聊天。删除批次或知识库后，检查向量也已清理。

离线运行 `backend/.venv/Scripts/python -B -m pytest backend/tests -q -p no:cacheprovider`。单独的真实 HTTP 复测会调用付费模型，使用临时 SQLite 库、随机向量集合和自制样例，正常退出时清理。

```powershell
backend/.venv/Scripts/python -B backend/tests/rag_http_live.py --env-file .env.real --allow-paid
```

## 故障排查

启动时检查模型配置、Milvus 和本地 BGE，云端鉴权在首次实际请求时验证。向量索引失败时检查服务、集合结构和模型维度，修复后在资料页重试。重试沿用已保存的块 ID。

导入长记录时，每次向量请求最多发送 8 个知识块，成功后立即写入 Milvus。遇到 HTTP 429 时，按服务返回的等待时间或 15、30、60、60 秒分批退避，最多额外尝试 4 次。若服务明确返回余额或配额不足，或要求等待超过 120 秒，停止本轮处理。消息中心可查看当前进程的知识块进度。进度暂不可见时可稍后刷新，刷新不会发起付费重试。

若仍失败，请在原会话点击“重试处理”，无需再次上传文件。多批次重试会核对账号、知识库、文档和知识块 ID，跳过已写入的块。只有整份记录完成后才开放检索。模型或索引异常会返回错误，失败回答不写入历史。无证据时直接提示资料不足。

检索按知识库与筛选规则限定可见块，BM25 和向量结果通过 RRF 合并，BGE 对可见消息片段重排。共享块的向量包含导入时的完整块语义，发送人和时间筛选会约束重排文本及最终引用。聊天摘要、待办提取与报告共用本进程的模型连接。具体限制和回退行为见[智能体验收说明](qa/agent-chat.md)。
