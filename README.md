# 多源智能知识库与信息处理系统设计与实现

**第四阶段 · 五人开工指南**　先读 [公共开发规范](docs/03-公共开发规范.md)，再按姓名打开任务书。任务书中的日期为计划，验收以实际测试记录为准。

| 成员 | 个人任务书 |
|---|---|
| 龙智森 | [组长与RAG核心](docs/04-龙智森-组长与RAG核心开发任务书.md) |
| 杜恩泽 | [Web前端](docs/05-杜恩泽-Web前端开发任务书.md) |
| 王俊康 | [后端与数据库](docs/06-王俊康-后端与数据库开发任务书.md) |
| 卢梓铭 | [文档处理与入库](docs/07-卢梓铭-文档处理与入库开发任务书.md) |
| 樊丰源 | [Agent与智能信息处理](docs/08-樊丰源-Agent与智能信息处理开发任务书.md) |

当前代码为第三阶段模拟基线。前端为 Vue 3 + TypeScript + Element Plus，后端为 FastAPI，接口遵循 [v1.0.0 协作规范](docs/02-数据库与接口协作规范.md)。[架构与目录](docs/01-项目总体架构与目录规范.md) 描述最终目标。

**仅供本机联调。** 使用测试账号和脱敏文档。模拟服务单进程、内存存储，重启会清空全部数据和令牌。请勿对外部署或输入真实密码。无需模型密钥、数据库、GPU 或旧项目目录。

## 本机启动

建议 Python 3.12、Node.js 24、npm 11。在仓库根目录打开两个 PowerShell 终端。首次克隆时先安装依赖，已有环境可跳过前两条安装命令。

后端终端

```powershell
python -m venv backend/.venv
backend/.venv/Scripts/python -m pip install -r backend/requirements.txt
backend/.venv/Scripts/python -B -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

前端终端

```powershell
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

打开 [联调页面](http://127.0.0.1:5173) 或 [Swagger](http://localhost:8000/docs)。先注册测试账号，创建知识库，上传一份 UTF-8 的 Markdown 或 TXT。点击分析，进入问答查看来源，再生成报告并下载 Markdown。后端重启后需重新注册。停止服务在两个终端分别按 Ctrl+C。

也可在根目录使用 `docker compose up --build`，通过 [Nginx](http://127.0.0.1:8080) 访问。停止用 `docker compose down`。本地和容器启动二选一，避免端口冲突。Compose 只包含模拟前后端。环境模板中 WEB_PORT 供 Compose 使用，APP_MODE 仅接受 mock，其余字段为真实服务预留。

## 目录与交接

| 主责 | 修改入口 | 当前已有 | 下一步 |
|---|---|---|---|
| 龙智森 | backend/app/rag、providers、contracts | 接口类型、分块隔离、简单字符串排序和流式摘录 | 接入向量化、Milvus、BM25、融合与重排、模型回答 |
| 杜恩泽 | frontend/src | 登录、知识库、文档、问答、报告联调页 | 细化页面、轮询、异常反馈和来源展示 |
| 王俊康 | backend/app/api、core、db、services、main.py、migrations、deploy | 21 个路由、模拟账号与会话、内存数据、Nginx | MySQL 持久化、正式鉴权、后台任务、部署 |
| 卢梓铭 | backend/app/documents | 文件校验、TXT/MD 分块和删除，PDF 仅模拟 | 真实 PDF 解析、私有存储、重试清理 |
| 樊丰源 | backend/app/agent | 本地摘录与固定网络示例、模拟摘要及报告 | 搜索工具、模型分析、故障降级 |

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
