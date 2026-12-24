# 集中联调第二轮：后端、浏览器与 MySQL 8.4 复验

- 日期：2026-12-24（北京时间）
- 负责人：王俊康
- 分支：`fix/chat-import-limit`
- 基线：`main` · `4b0fdd7`（含 `c7ff65b` 后真实 RAG、聊天分组切块与 Agent 整合）
- 协同复验 PR：[杜恩泽 #7](https://github.com/Hui-size/campus-message-search-reminder/pull/7) · `a1158b0`

## 1. 自动回归

工作区使用仓库锁定依赖，并安装可选词法检索包 `jieba 0.42.1`、`rank-bm25 0.2.2` 后执行：

```powershell
backend/.venv/Scripts/python -B docs/contracts/check_examples.py
backend/.venv/Scripts/python -B -m pytest backend/tests -q -p no:cacheprovider
backend/.venv/Scripts/python -m pip check
```

结果：

```text
OK: 30 operations, 36 models, 3 streams, 4 edge cases
180 passed, 1 warning
No broken requirements found.
```

唯一警告仍是上游 Starlette TestClient/httpx 弃用提示。主线测试已包含聊天边界、分组切块、持久化、权限、提醒、Agent、真实 RAG 离线生命周期和 HTTP 脱敏故障测试；本分支另加 2 项 Compose/Dockerfile 可选真实 RAG 配置守卫。

前端在主线的锁定依赖下执行：

```powershell
npm.cmd test
npm.cmd run build
```

实际为 14 项单元测试全部通过，`vue-tsc --noEmit` 与 Vite 生产构建通过。

## 2. Mock 与 SQLite 浏览器原始回归

使用隔离的前端开发服务器、真实 FastAPI 后端和无头 Chrome。后端分别以 `APP_MODE=mock` 与独立文件 `APP_MODE=sqlite` 启动；SQLite 数据库与附件目录不进入仓库。每种后端执行：

```powershell
npm.cmd run test:browser
```

两种模式下四个原始脚本均原样通过：

```text
Browser smoke OK
Import recovery OK: pending polling, failed retry, stop on leave
Conversation isolation OK: stale response blocked and queued suggestions cleared on session change
Browser feature regression OK: multi-suggestions, conflict, reschedule, filters, scoped summary/report
```

这同时验证了 C7 轮指出的摘要正文、UTC/北京时间比较和动态日期问题在最新主线及待合入 PR 中均不再复现。

## 3. PR #7 交叉复验

在独立 worktree 检出 `origin/fix/frontend-regression` 的 `a1158b0`，使用同一端口隔离的 Mock、SQLite 后端分别执行三组命令：

```powershell
npm.cmd run test:browser
npm.cmd run test:real-suggestions
npm.cmd run test:upload-limits
```

两种后端结果均通过：

- 四个原始浏览器脚本全部通过。
- 两件事样例通过真实 `/api/task-suggestions` 接口展示两条建议，证据独立、地点不串用、不自动创建待办。
- 页面粘贴 1 MiB、2 MiB 均成功且各保存一条原消息；2 MiB + 1 字节在前端提示并拦截，只发生前两次导入请求，第三个独立群没有半批消息。

复验结果已回写到 [PR #7 评论](https://github.com/Hui-size/campus-message-search-reminder/pull/7#issuecomment-8020894894)，未发现需要修改该 PR 的问题。

## 4. 真实 MySQL 8.4.3 复验

本机没有 Docker CLI/守护进程、可用 WSL Linux 发行版或已安装 MySQL；本次使用 Oracle 官方 MySQL Community Server 8.4.3 Windows 便携包在临时目录启动真实 `mysqld`，不是 SQLite 或内存替身。验证后正常关闭并清理。

### 4.1 建库与升级

```text
fresh OK 101
upgrade OK 101
ORM 11
```

另建空库执行最新 `docs/contracts/schema.sql`，实际创建 11 张表，再以 `APP_MODE=mysql`、`RAG_MODE=mock` 启动真实 Uvicorn 并通过 HTTP 导入与问答。

### 4.2 新分块、长消息与引用

- 课程群 5 条原消息写入 2 个聊天块和 5 条有序映射；第一块关联 3 条消息（张老师与林同学），第二块关联次日 2 条消息。
- 只筛选张老师追问“蓝组项目报告后来改到几点？”时，返回原消息第 1、3、4 条；回答展示北京时间 `2026-12-21 10:00`、改期消息 `2026-12-22 09:00`，不含林同学正文。
- 501 字长消息保留完整原消息，切成 2 个独占块/映射；数据库长度和块数均核对通过。
- 未筛选普通问答保存 2 条历史并返回 SSE `done`；MySQL 原始值均为 `filters IS NULL = 1`、`JSON_TYPE(filters) = NULL`。筛选问答的 2 条记录均为 JSON `OBJECT`。
- 正常重启 Uvicorn 后重新登录，仍读取到 1 个库、5 条课程消息、2 个会话和 4 个 ready 批次。

### 4.3 UTF-8 字节边界贯穿真实 HTTP 与 MySQL

在独立来源逐个提交一条有效消息，正文总 UTF-8 字节数分别为 1 MiB、2 MiB、2 MiB + 1：

| 输入 | HTTP | 数据库结果 |
|---|---|---|
| 1 MiB | 202，后台 ready | 原消息 1 条；2098 个块及映射 |
| 2 MiB | 202，后台 ready | 原消息 1 条；4195 个块及映射 |
| 2 MiB + 1 | 413 `FILE_TOO_LARGE` | 文档表无该批次，原消息、块、映射均无半批 |

该结果同时覆盖浏览器/API 表单字节计数、MySQL MEDIUMTEXT、批量块映射写入、后台状态和错误响应。

## 5. Compose 真实 RAG 配置

Docker daemon 不可用，因此本次**没有执行镜像构建或 `compose up`，也没有调用真实 Milvus、付费 Embedding/DeepSeek 或下载 BGE 权重**。已做以下可重复静态验证：

- 下载独立 Docker Compose CLI `v5.8.1`，以 `.env.mysql.example` 执行 `config --quiet`，默认 mock 配置通过；展开结果确认 `RAG_MODE=mock`、`INSTALL_RAG=0`、模型目录只读挂载和 `host.docker.internal` 映射。
- 用进程级覆盖设置 `RAG_MODE=real`、`INSTALL_RAG=1`、`MILVUS_URI=http://milvus:19530` 与占位云配置，再次执行 `config --quiet` 通过，后端构建参数与运行环境按预期展开。
- Dockerfile 仅在 `INSTALL_RAG=1` 时安装 `backend/app/rag/requirements.txt`；默认 mock 部署不承担模型依赖体积。
- 未将占位云密钥写入仓库或构建到镜像；实际 `.env.mysql`、BGE 目录与云密钥仍需各自在本机私有保管。

仍需带 Docker 的独立环境复验：`up -d --build`、三服务健康、Nginx SSE、实际 Milvus/云模型导入与问答、向量删除和私有卷备份恢复。该边界不能用本机真实 MySQL 结果代替。

## 6. 交付内容

- 保持 2 MiB 粘贴/文件边界实现与回归不变，确认 Mock、SQLite、MySQL 三条后端路径一致。
- 完成新分块、长消息、发送人筛选和重启在真实 MySQL 8.4 上的交叉复验。
- 为 MySQL Compose 增加可选真实 RAG 构建开关、Milvus/模型配置透传、只读权重挂载与宿主机网关；更新部署和真实 RAG 文档。
- 将 `backend/var/` 整体列为私有运行目录，避免本地数据库、附件或浏览器测试产物误提交。
- 在 PR #7 留下王俊康的 Mock/SQLite 复验结论；未替杜恩泽修改其测试文件，也未重新创建 PR。
