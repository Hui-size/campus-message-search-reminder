# 面向聊天记录的智能体检索与待办提醒系统设计与实现

用户只记得“老师说过要交一个文件”，却忘了在哪个群、何时发过、后来有没有改期。系统应让用户用自己的话找回对话，看到谁在什么时候说了什么，核对要求后再决定是否设置提醒。

**首版范围**　用户主动粘贴或上传有权使用的聊天文本，在私有消息库内按会话、发送人和日期检索，查看原消息及前后文。智能体组合检索、原文读取和任务提取工具，生成带依据的待办建议。用户确认后可修改、完成、取消待办，并查看站内提醒、聊天摘要和 Markdown 汇总报告。

**边界**　不自动读取微信或 QQ，不要求开发实时聊天、邮箱同步、OCR 或系统外推送。关闭网页时不会主动弹窗，重新进入时补查到期和逾期事项。保留原有附件、报告与公开信息查询能力，聊天内容默认不用于联网搜索。调用云端向量或生成服务前说明发送范围并取得授权，课堂演示只用脱敏或自制数据。

## Windows 快速部署

安装并启动 Docker Desktop，切换至 Linux 容器。解压到独立目录后双击根目录的 [campus.cmd](campus.cmd)，或在 PowerShell 中运行以下命令。

```powershell
.\campus.cmd start
.\campus.cmd status
```

首次构建需要联网。看到 Ready 后打开 [校园工作空间](http://127.0.0.1:8080)，自行注册账号。默认使用 MySQL 8.4 和离线规则处理，数据保留在 Docker 卷内。停止用 `.\campus.cmd stop`，重新启动可用 `.\campus.cmd start -NoBuild`。请妥善保管自动生成的 `.env.mysql`，切勿提交或转发。

[部署、备份与恢复](docs/deployment-mysql.md) · [第八步验收记录](docs/qa/stage-8-deployment.md) · [真实模型配置](docs/deployment-mysql.md#21-可选接入真实-rag)

## 微信、QQ与表格导入

在「消息中心」打开会话，点击「导入记录」，粘贴多条脱敏消息后点击「导入文本」。例如直接粘贴以下任意一种记录。

```text
张老师 2026年12月21日 下午2:30
周五前交报告
提交方式：学习通
小李：收到
```

```text
2026/12/21 14:35:40 小王(12345)
已经提交
```

- 预览阶段不会新建消息。核对发送人、分条和时间，误拆的内容可并入上一条。日期沿用上文的日期，今天、昨天和星期按北京时间推算，只有月日时使用当年。缺失字段可统一补齐，已有值会保留。点击「确认导入」后按原有流程入库，时间保留到分钟。
- 以标准记录开头的文本或 TXT 保持一键导入，续行仍属于上一条消息。如果混有不同格式，请粘贴后先点「预览校对」。
- 可选择 UTF-8 的 TXT、CSV、JSON 或单工作表的 XLSX。CSV 和 Excel 首行用「时间」「发送人」「正文」，JSON 可用消息数组，如 `[{"sender":"小李","time":"2026-12-21 14:32","body":"收到"}]`。日期时间建议写成文本或使用 Excel 日期时间单元格。原文件与转换后的文本各不超过 2 MiB，单次预览最多一万条。
- 普通预览在项目后端处理。真实模式下，主动选择「AI 辅助」并同意发送后，才会将本次粘贴原文发给云端模型辅助分条，每次最多 4000 字符。正式导入仍沿用原有云端向量化授权。请只使用有权处理的脱敏资料。

## 本轮交接

默认 `APP_MODE=mock` 仍是聊天与待办的单进程内存联调框架，启动后新建知识库，在「消息中心」创建会话，导入[课程群样例](tests/chat-demo.txt)或粘贴文本（UTF-8，最多 2 MiB）。按发送人、日期或正文搜索，点「上下文」核对改期消息，清空筛选后勾选第 1、3、4 条，点「提取待办」。核对标题、负责人、提交渠道与北京时间，点击「确认创建」后才会保存。可用未来两分钟作为提醒时间，设置更晚的截止时间，观察站内提示。删除批次请到「资料」页，保留已确认的待办并提示来源失效。

**联调边界**　待办建议会解析北京时间，遇到不确定或冲突的时间需手动核对，提醒时间由用户填写。页面打开时每分钟检查当前库，恢复焦点时补查。关闭页面不推送。`mock` 模式重启清空数据；`feature/backend` 新增 `mysql` 持久模式及用于自动验收的 `sqlite` 文件模式，账号、库、原消息、分块与映射、已确认待办、AI 对话筛选范围、报告和普通附件均经过 SQL 事务保存，重启后仍可读取。默认检索仍是不联网的确定性本地实现；不要用真实隐私数据测试。

**五人联调基线 v2.0.0**　[分工与接口](docs/02-数据库与接口协作规范.md) · [OpenAPI](docs/contracts/openapi.json) · [字段示例](docs/contracts/examples.json) · [模块签名](docs/contracts/modules.pyi) · [数据库迁移](backend/migrations/README.md) · [MySQL 持久部署](docs/deployment-mysql.md)。启动后在 Swagger 看 30 个操作。浏览器消息中心支持导入与待办，带会话筛选的 SSE、摘要和报告可通过接口测试。问答页已支持按群、发送人和时间检索并点击来源。

**第七步 · 聊天助手**　[多任务问答、智能处理授权和摘要导出](docs/assistant.md) · 在智能问答中选择群聊，输入“总结群聊，列出任务并整理成待办”。逐项核对并填写提醒时间后才会保存。

**真实问答**　SQLite 和 MySQL 均可通过 `RAG_MODE=real` 接入 Milvus、BM25、BGE、并行云 Embedding 和 DeepSeek。默认离线，启用真实模式会将导入正文及问答相关内容发送到云服务并可能产生费用。准备好本地权重和私有配置后，按[真实检索启动与验收](docs/real-rag.md)操作。历史检索实验见[聊天 RAG 验证](docs/qa/rag-chat.md)。

先读 [总体架构](docs/01-项目总体架构与目录规范.md)、[新增接口设计与原版契约](docs/02-数据库与接口协作规范.md) 和 [公共开发规范](docs/03-公共开发规范.md)。历史验证见 [RAG 记录](docs/qa/rag.md)。

| 人员 | 分支 | 本轮任务 |
|---|---|---|
| [龙智森](docs/04-龙智森-组长与RAG核心开发任务书.md) | feature/rag | 组长与消息检索 |
| [杜恩泽](docs/05-杜恩泽-Web前端开发任务书.md) | feature/frontend | 前端与提醒展示 |
| [王俊康](docs/06-王俊康-后端与数据库开发任务书.md) | feature/backend | 后端、权限与提醒服务 |
| [卢梓铭](docs/07-卢梓铭-文档处理与入库开发任务书.md) | feature/documents | 聊天解析与入库 |
| [樊丰源](docs/08-樊丰源-Agent与智能信息处理开发任务书.md) | feature/agent | 智能体与待办提取 |

`mock` 仅供本机联调，使用测试账号和脱敏文档，单进程内存存储，重启会清空数据和令牌。需要重启保留时按下文或 [MySQL 持久部署](docs/deployment-mysql.md) 选择文件 SQLite 本机复验或 MySQL Compose。不要把测试密码或真实聊天提交到仓库。

## 智能体使用

选择聊天消息后点击“提取待办”，核对原文、负责人、地点和时间。改期时选择更新已有待办，核对变更后再确认。选择报告页的会话与时间范围可生成摘要和报告。真实模式会调用云模型整理要点，模型失败或输入过长时使用本地规则。详见[智能体运行与验收](docs/qa/agent-chat.md)。

## 本机启动

建议 Python 3.12、Node.js 24、npm 11。在仓库根目录打开两个 PowerShell 终端。首次克隆时先安装依赖，已有环境可跳过前两条安装命令。

后端终端

```powershell
python -m venv backend/.venv
backend/.venv/Scripts/python -m pip install -r backend/requirements.txt
backend/.venv/Scripts/python backend/app/media_setup.py
backend/.venv/Scripts/python -B -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

前端终端

```powershell
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

打开 [联调页面](http://127.0.0.1:5173) 或 [Swagger](http://localhost:8000/docs)。先注册测试账号，创建知识库，上传一份 UTF-8 的 Markdown 或 TXT。点击分析，进入问答查看来源，再生成报告并下载 Markdown。后端重启后需重新注册。停止服务在两个终端分别按 Ctrl+C。

**管理群聊与私聊**

在消息中心点击当前会话名称旁的「···」。同名会话请核对确认框中的编号与下拉列表中的编号。

- 重命名会话会同步更新关联的聊天记录文件名，保留原消息和索引。
- 清空聊天记录会保留会话，可重新导入相同内容。删除会话会同时移除会话本身。两种操作均需确认，且无法撤销。
- 清理仅针对当前账号、知识库与会话的导入批次、消息、知识块、映射和向量。已保存的待办保留并标记来源失效，相关报告与问答按原有来源删除规则处理。处理中请等导入完成后再操作。

**图片、语音和视频导入**

在「消息中心 → 导入记录 → 图片 / 语音 / 视频」选择文件。核对正文、发送人和北京时间后点击「导入消息」。如果截图里有多人对话，可点击「加入文本一起编辑」，按每行一条的格式拆分。已粘贴文本时合并到草稿后统一导入。识别不自动推断发送人和时间。

- 支持 PNG、JPEG、WebP，最多 1600 万像素且单边不超过 8192。使用 [RapidOCR](https://github.com/RapidAI/RapidOCR) 提取文字。
- 支持 WAV、MP3、M4A、AAC、AMR、FLAC、OGG、Opus，以及 MP4、MOV、WebM、MKV 的首条音轨。每次一个文件，最大 20 MiB，音轨最多 5 分钟。视频仅转写人声，不提取画面。微信专有 SILK 请先转换为 WAV。
- 后端 CPU 转写使用 [sherpa-onnx 中文 Paraformer 小模型](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models)。本机首次运行安装命令下载约 78 MB，离线安装可在 media_setup.py 后追加已下载的 sherpa-onnx-paraformer-zh-small-2024-03-09.tar.bz2 路径。脚本校验 SHA-256 并安装至 backend/models/paraformer，Docker 构建时自动安装。更新依赖后重启后端，容器部署需重新构建镜像。
- 识别接口需要登录，原文件仅在服务端临时处理。只有确认导入后的文本进入消息、检索、待办及报告流程。真实模式下仍需授权发送文字至云端。原消息引用指向校对后的文字，不提供音视频回放。

仅需内存演示时，可单独运行 `docker compose up --build`。它使用另一份编排，重启会丢失演示数据。默认也使用 8080 端口，请先停止持久部署或改用其他端口。

## 目录与交接

| 负责人 | 个人分支 | 本轮首个可验证成果 |
|---|---|---|
| 龙智森 · 组长与消息检索 | `feature/rag` | 用同名群、同名发送人和两次改期通知做检索测试。确认过滤在两路召回前生效，引用能还原原始消息。 |
| 杜恩泽 · 前端与提醒展示 | `feature/frontend` | 用下方对话做出消息列表、定位高亮与待办确认卡。未确认的建议不能出现在正式待办列表中。 |
| 王俊康 · 后端、权限与提醒服务 | `feature/backend` | 先给出导入、定位、确认、查询到期事项的模拟响应。让同一用户重复确认两次只生成一条待办。 |
| 卢梓铭 · 聊天解析与入库 | `feature/documents` | 让示例文本经粘贴和 UTF-8 TXT 两种方式得到相同的五条消息，保留原始顺序、时间、发送人和正文。 |
| 樊丰源 · 智能体与待办提取 | `feature/agent` | 用示例对话返回一条待核实的任务建议，保留原通知和改期证据。只有闲聊时返回空列表。 |

模块组合入口为 [Workspace](backend/app/services/workspace.py)。上传同步处理后模拟返回 pending，重新查询可见最终状态。模拟检索即使问题不相关也可能返回片段，分数为演示值。报告与摘要使用模板，网络来源为 example.org 示例，无外部请求。不能将联调结果当作模型效果或正式验收结果。

## 契约与测试

[OpenAPI](docs/contracts/openapi.json) 是 Swagger 和前端类型的数据源。[Python 签名](docs/contracts/modules.pyi) 对应 [运行时公共类型](backend/app/contracts/__init__.py)。[示例数据](docs/contracts/examples.json) 可独立使用。修改公共字段前通知调用方，同步更新声明、实现及测试。

从项目根目录执行以下检查。前端类型只在 OpenAPI 有变更时重新生成。

```powershell
backend/.venv/Scripts/python -B docs/contracts/check_examples.py
cd backend
.venv/Scripts/python -B -m pytest -q -p no:cacheprovider
cd ../frontend
npm run types
npm test
npm run build
cd ..
backend/.venv/Scripts/python -B tests/smoke.py
```

浏览器用例需要本机 Chrome，使用 Edge 时先设 `$env:BROWSER_CHANNEL='msedge'`。测试会启动独立的临时端口并在完成后关闭。可向 smoke.py 传入自定义构建目录。团队使用个人功能分支和 Pull Request，提交前检查未包含密钥、虚拟环境、真实资料及数据库文件。
