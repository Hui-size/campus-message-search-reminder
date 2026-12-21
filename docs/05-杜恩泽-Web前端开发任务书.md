# 杜恩泽 · Web前端开发任务书

多源智能知识库与信息处理系统设计与实现 · 成员二 · 2026 年 12 月 21–31 日

**首次提交目标**　在资料页加上文档状态中文映射和轮询，切库时终止旧轮询。用 pending → indexing → ready 和 failed 两组模拟响应验证，不必等待真实解析完成。

[公共规范与环境安装](03-公共开发规范.md#1-第一次拿到工程) · [接口与数据约定](02-数据库与接口协作规范.md) · [样例数据](contracts/examples.json) · [首个代码入口](../frontend/src/views/Workspace.vue)

个人分支 `feature/frontend`。先按公共规范安装前后端依赖并启动两个终端。本任务书中的新增文件名为建议，现有调用签名以 [modules.pyi](contracts/modules.pyi) 和 [OpenAPI](contracts/openapi.json) 为准。

## 1. 先看这些文件

- [Workspace.vue](../frontend/src/views/Workspace.vue) 已串起主流程，目前主要靠手动刷新。优先拆出资料列表、聊天区、报告区，保留已有流程。
- [Login.vue](../frontend/src/views/Login.vue)、[session.ts](../frontend/src/stores/session.ts)、[路由](../frontend/src/router/index.ts) 管理登录和切库。
- [请求封装](../frontend/src/api/index.ts) 提供 api、ask、download，配合 [SSE 解码](../frontend/src/api/sse.ts) 和 [来源组件](../frontend/src/components/Sources.vue)。只改 frontend/，接口问题附实际响应交王俊康。

## 2. 先跑通一个例子

在页面注册一个临时账号，创建“课程甲”，上传含“蓝组答辩地点为松林楼 307 室”的通知.md。切到问答提问，勾选联合检索后再次提问。应展示本地来源和示例网络来源。模拟后端通常在首次查询时已经 ready，需要另用延迟响应测轮询。

以下代码可在已有 Vue 组件的异步方法中使用。api 已带 /api 前缀并解包 data，不要再次取 data.data。

```typescript
import { api, type Model } from '../api'

async function listDocuments(kbId: string) {
  return api<Model['Document'][]>(
    '/documents?kb_id=' + encodeURIComponent(kbId)
  )
}
```

从根目录另开终端检查现有 SSE 拆包和失败处理。

```powershell
cd frontend
npm test
npm run build
```

## 3. 实现顺序与调用关系

1. 用 POST /auth/register、/auth/login 和 GET /auth/me 验证登录态。401 清理过期会话，404 刷新列表。切库清空旧消息、报告、分析结果和未结束请求，防止晚到的响应覆盖新库。
2. /kbs 支持新建、列表、详情、删除确认。文档每次 multipart 上传一个 file 和 kb_id，多选逐一提交。GET /documents/{doc_id} 每 2 秒查询一次。pending、parsing、indexing 显示进度，ready 可分析，failed 显示原因及 POST retry，delete_failed 重试 DELETE。删除中禁用重复操作。离开页面或进入终态停止轮询。
3. POST /chat/conversations 建会话。ask 传 kb_id、conversation_id、question、mode。delta 逐段显示，sources 呈现引用和 warnings，done 后拉历史核对。error 或意外断流时保留失败提示并重拉历史，不自动再发问题。禁止并发发送同一会话的第二条。
4. LocalSource 展示文件、页码或片段 ID、摘录。WebSource 展示标题、链接和摘要。仅允许 HTTP/HTTPS，按 ref 显示。报告预览禁用原始 HTML。用 POST /analyze 呈现 summary、keywords 和 key_points，POST /reports 生成，download 下载，失败不保存错误 JSON。
5. 接口类型来自 OpenAPI。契约更新后用 npm run types 重新生成，提交实际组件、package.json 和相应 lockfile 的差异。

## 4. 每日交接

| 日期 | 当日可检查的成果 |
|---|---|
| 12/21 | 启动基线，核对注册、资料、对话、报告四个入口。 |
| 12/22 | 与王俊康对一次 401 和登录响应，交导航与页面状态草图。 |
| 12/23 | 实现认证、知识库增删、空列表和切库清理。 |
| 12/24 | 接入上传、轮询、删除与失败重试，搭建聊天历史。 |
| 12/25 | 与王俊康联调真实注册至问答来源主流程。 |
| 12/26 | 联调流式回答、本地与网络来源及降级提示。 |
| 12/27 | 完成全文分析结果、报告预览及 Markdown 下载。 |
| 12/28 | 交可构建前端，检查按钮禁用、加载、窄屏和错误提示。 |
| 12/29 | 测试断流、超时、越权、快速切库与重复上传。 |
| 12/30 | 在部署地址复测 Nginx 流式显示，整理截图和操作指南。 |
| 12/31 | 复验问题并演示全流程。 |

## 5. 提交前逐项验证

- [ ] npm test 和 npm run build 通过。根目录运行 README 浏览器用例，确认已有选择器或同步更新测试。
- [ ] 并发切库不会显示前一库的数据，取消删除无副作用，失败可继续操作。
- [ ] 中文被拆成多个网络包仍可读，刷新后引用编号一致。断流不重复生成。
- [ ] 空结果、断网、无权限有明确反馈，报告文件为可阅读的 UTF-8 文本。

**交付**　frontend/、页面操作指南、关键截图、测试记录。由王俊康核对请求与错误格式，樊丰源核对来源及报告，龙智森复验主流程。

提交到个人分支，在 PR 中按 [公共验收模板](03-公共开发规范.md#4-真实服务联调与证据) 区分模拟和真实结果，记录失败与未测项。测试记录建议放在 `docs/qa/frontend.md`。涉及共享文件的改动先通知维护人。
