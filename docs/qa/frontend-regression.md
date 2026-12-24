# 前端原始浏览器回归复验记录

- 负责人：杜恩泽
- 分支：`fix/frontend-regression`
- 基线：`main` · `4b0fdd7`（通知记录为 `c7ff65b`，开工时远端主线已新增阶段 2–4）
- 复验日期：2026-12-24（北京时间）
- 浏览器：Microsoft Edge Chromium，Playwright 无头模式
- 前端：Node.js 24.18.0、npm 11.16.0、Vite 7.3.8

## 本轮修改

主线已包含组长对前端页面和原测试脚本的修改，本轮保留这些改动，在此基础上补齐可重复验收：

1. `frontend-features.mjs` 不再把浏览器日期固定在下一年的 12 月 22 日。浏览器 `Date.now()` 固定为启动测试时的真实时钟，所有建议截止、提醒、改期和报告时间都从该时刻按 `Asia/Shanghai` 日历生成。
2. “今晚提交材料”的截止与提醒分别取当前时刻后 2 小时、1.5 小时，保证服务端接受且前端“临近 24 小时”可验证；跨午夜时“今日”计数自动取 0 或 1，不再假定测试一定运行于 22 日。
3. 页面仍断言北京时间展示文本；接口结果中的 UTC/带偏移时间使用 `Date.parse` 比较是否代表同一时刻，不再比较字符串格式。
4. 保留主线已修正的摘要断言：上传 `demo.md` 后，在 `.analysis-result` 中验证摘要包含实际正文“文档样例”，不再等待旧模拟文案。
5. 新增 `real-suggestions.mjs`：不拦截建议接口，使用页面导入两件事样例并调用当前后端真实 `/api/task-suggestions`，验证两条建议、独立证据、地点不串用及未自动创建待办。
6. 新增 `import-size-boundary.mjs`：从页面粘贴恰好 1 MiB、2 MiB、2 MiB 加 1 字节。前两者应返回 202 并成为可用消息；超限应显示“聊天文本最多 2 MiB，请分批导入。”，且不发送第三个导入请求、不留下半批数据。

## 执行命令

浏览器脚本均要求后端运行在 `127.0.0.1:8000`，Vite 运行在 `127.0.0.1:5173`：

```powershell
cd frontend
$env:BROWSER_CHANNEL = "msedge"
npm.cmd test
npm.cmd run build
npm.cmd run test:browser
npm.cmd run test:real-suggestions
npm.cmd run test:upload-limits
```

SQLite 后端使用独立文件库与独立存储目录：

```powershell
$env:APP_MODE = "sqlite"
$env:DATABASE_URL = "sqlite+pysqlite:///./backend/var/frontend-regression-qa.db"
$env:SESSION_SECRET = "frontend-regression-only-session-secret-2026"
$env:STORAGE_DIR = "D:\chat\_frontend_regression_storage"
backend\.venv\Scripts\python.exe -B -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

## 实际结果

| 环境          | 检查                                | 结果                                                                                   |
| ------------- | ----------------------------------- | -------------------------------------------------------------------------------------- |
| Mock          | `npm.cmd run test:browser`          | 四个原始脚本全部通过：冒烟、导入恢复、会话隔离、多建议专项                             |
| SQLite 文件库 | `npm.cmd run test:browser`          | 四个原始脚本全部通过                                                                   |
| Mock + SQLite | `npm.cmd run test:real-suggestions` | 两模式通过；真实接口返回“提交项目报告”“报名答辩”，地点只出现在蓝组证据，待办列表仍为空 |
| Mock + SQLite | `npm.cmd run test:upload-limits`    | 两模式通过；1 MiB、2 MiB 均 202/ready，2 MiB + 1 字节在页面拦截，超限群 0 条消息       |
| 前端静态回归  | `npm.cmd test`                      | 14/14 通过                                                                             |
| 前端静态回归  | `npm.cmd run build`                 | 类型检查与 Vite 生产构建通过                                                           |
| 契约          | `docs/contracts/check_examples.py`  | 30 个操作、36 个模型、3 组事件流、4 个边界样例通过                                     |

## 复测边界

- SQLite 只作为独立文件库的事务与页面联调复验环境，不代表 MySQL 或 Docker/Nginx 部署验收。
- 本轮浏览器验证未开启真实 Milvus、付费 Embedding/DeepSeek 或云端联网检索；`test:real-suggestions` 验证的是未拦截的建议接口及当前规则提取结果，不冒充云模型准确率测试。
- 临时 SQLite 数据库和存储目录仅用于本次隔离测试，位于被忽略的 `backend/var` 与工作区外临时目录，不属于提交内容。

## 新版电脑端兼容复验

本地集成基线为合入 #8 的 main（`ef1b42d`）、`stage-5-stable`（`d3a3aef`）和 #7（`a1158b0`）。以上原始记录对应旧页面，本节对应新版页面。

- 保留按北京时间动态生成的日期和改期断言。新待办列表按实际日期检查“今日”数量，同时核对行内月日、时分及悬浮提示中的完整截止时间。
- 报告页保留时间范围校验、摘要、引用定位、阅读切换与 Markdown 下载一致性检查。
- 切换到超限会话后应清除上一会话的导入状态。验证 1 MiB 和 2 MiB 可导入，超出 1 字节时不发出第三次请求且该会话无残留消息。
- 使用 Chrome 无头模式在 Mock 与独立 SQLite 文件库各运行 `test:browser`、`test:real-suggestions`、`test:upload-limits`，两种模式各 6 个脚本均通过。前端单测 14 项通过，类型检查和构建通过。
- 后端 180 项测试通过，Compose 的 mock 和 real 两种配置均通过静态解析。未启动 Docker 服务或调用云模型，此处不涵盖真实 MySQL、Milvus、模型与 Nginx 的端到端验收。
