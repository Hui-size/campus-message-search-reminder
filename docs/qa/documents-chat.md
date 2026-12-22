# 聊天解析与入库 v2 交付实测记录

- 日期：2026-12-22（北京时间）
- 负责人：卢梓铭
- 分支：`feature/documents`
- 基线：`main` · 交接提交 `5a0c2de`（已确认是当前分支祖先）
- 代码状态：仅新增/修改 `backend/app/documents/` 与本人测试；未改服务层、路由、迁移和 RAG。
- 权限边界：解析与分块函数不读取登录态、不判断资源归属、不写死用户或知识库；scope 由调用方传入，鉴权仍由服务层负责。

## 1. 已执行结果

```powershell
backend/.venv/Scripts/python -B docs/contracts/check_examples.py
backend/.venv/Scripts/python -B -m pytest backend/tests/test_inbox.py backend/tests/test_contracts_v2.py backend/tests/test_chat_rag.py -q -p no:cacheprovider
backend/.venv/Scripts/python -B -m pytest backend/tests/test_documents_chat.py -q -p no:cacheprovider
backend/.venv/Scripts/python -B -m pytest backend/tests -q -p no:cacheprovider
```

实际结果：

```text
OK: 30 operations, 36 models, 3 streams, 4 edge cases
18 passed, 1 warning in 1.75s
28 passed, 1 warning in 0.71s
63 passed, 1 warning in 4.74s
```

基线在改代码前为 35 项通过；新增 28 项后全量为 63 项。唯一警告是上游 Starlette 对 TestClient/httpx 的弃用提示。

## 2. 解析边界

| 用例 | 输入 | 预期 | 实际 |
|---|---|---|---|
| 课程群五条 | `tests/chat-demo.txt` | 5 条、seq 1–5、顺序不变、+08:00 | 通过 |
| 坏行 | 第 2 行 `2026-02-30 09:01` | 错误含“第 2 行”和日期原因 | 通过 |
| BOM | 首行前加 `\ufeff` | 与无 BOM 结果完全一致 | 通过 |
| CRLF | 全文改为 `\r\n` | 与 LF 结果完全一致 | 通过 |
| 正文竖线 | `a|b` | 正文保留 `a|b` | 通过 |
| 多行续文 | 下一行 `补充` | 正文为 `a|b\n补充` | 通过 |
| 空发送人 | `时间 |  | 正文` | 错误含“第 1 行”和发送人原因 | 通过 |
| 重复短句 | 两条 `收到` | 两条都保留，seq 分别为 1、2 | 通过 |
| 空文件 | 仅空行 | `EMPTY_FILE` | 通过 |
| 2 MiB 上限 | 文件上传超过 2 MiB | 413 `FILE_TOO_LARGE` | 通过 |

解析器改动：兼容首行 BOM；错误信息细分为空字段、发送人超长、时间格式、日期无效；其余原有规则不变。

## 3. 分块与映射

新增 `backend/app/documents/chat_chunker.py`，提供纯函数 `plan_chat_chunks()`：

- 输入同一 `user_id`、`kb_id`、`source_id`、`doc_id` 的消息；跨这四者的输入直接拒绝；
- 按 `sent_at`、`seq` 排序，组内保序；
- 普通短消息可共享块，`position` 从 0 递增；
- 超过 `max_chars` 的长消息拆成多个独立块，仍关联同一 `msg_id`；
- 每条映射同时给出 `excerpt`、原文 `body_start/body_end`、块内 `chunk_start/chunk_end`、`position`；
- 不生成 `chunk_id`；服务层可选用 `chunk_key` 在重试时复用 ID；
- 默认参数为 `max_chars=500`、`max_messages=8`、`gap_seconds=1800`、`separator="\n"`，**上线前需与王俊康、龙智森确认**。

### 3.1 课程群示例

默认参数下，五条消息按 30 分钟间隔自然分成两个块：

| 块 | 消息 | position | 原文区间 | 摘录 |
|---|---|---|---|---|
| 0 | m1 张老师 | 0 | 0:22 | 蓝组请在本周五 17:00 前提交项目报告。 |
| 0 | m2 林同学 | 1 | 0:5 | 交到哪里？ |
| 0 | m3 张老师 | 2 | 0:14 | 交到学习通，格式为 PDF。 |
| 1 | m4 张老师 | 0 | 0:33 | 蓝组报告改到 12 月 28 日 18:00 截止，提交方式不变。 |
| 1 | m5 林同学 | 1 | 0:8 | 收到，谢谢老师。 |

块内偏移同样连续：块 0 中三条消息的 `chunk_start/chunk_end` 为 `0:22`、`23:28`、`29:43`（分隔符为 1 个字符）。

### 3.2 501 字符长消息

| 块 | msg_id | position | 原文区间 | 块文本 |
|---|---|---|---|---|
| 0 | m-long | 0 | 0:500 | 前 500 字 |
| 1 | m-long | 0 | 500:501 | 最后 1 字 |

两段无重叠，拼接后与原文完全一致；两个块都关联同一个 `msg_id`。

### 3.3 混合块按发送人筛选

同一块包含“张老师 / 林同学 / 张老师”三条消息时：

```python
excerpts_for_sender(chunk, "张老师")
# ["蓝组交报告", "改到28日"]
```

只返回张老师自己的摘录，不会把林同学的“收到”拼进去。服务层生成 `ChatSource.excerpt` 时应使用每条映射的 `excerpt`，不要直接使用整个 `chunk.text`。

## 4. 交给王俊康/龙智森的接入说明

1. 解析后为每条消息补上 `user_id`、`kb_id`、`source_id`、`doc_id`、`msg_id`，再调用 `plan_chat_chunks(rows, source_name=群名, config=...)`。
2. 服务层为每个 `ChatChunkPlan` 分配 `chunk_id`；重试时可使用 `chunk_key` 查回原 ID，避免重复索引。
3. 落库时 `chunks` 取 `text`、`chunk_index`；`chunk_messages` 取每条映射的 `msg_id`、`position`。
4. 生成引用时，多消息块逐条使用映射的 `excerpt`；长消息段使用该段的 `excerpt`。这样按发送人筛选不会泄漏其他人的正文。
5. 当前 `chunk_messages` 表没有 `body_start/body_end` 列；如需把精确偏移持久化，请由王俊康评估迁移，纯函数已经提供这两个值。
6. 本模块不鉴权；调用前必须先校验 `scope == repo.scope(kb_id)`、来源属于该库，不能依赖本模块做权限判断。

## 5. 未完成与风险

- 尚未把 `plan_chat_chunks()` 接入 `services/inbox.py` 或 `services/persistent.py`，避免与王俊康的改动冲突；当前线上路径仍是旧的“每条消息 500 字、position=0”实现。
- 粘贴文本超过约 1 MiB 时，Starlette 表单默认上限会先返回 400（`Field exceeded maximum size of 1024KB`），到不了路由里的 2 MiB 校验；文件上传路径可正常返回 413。此为 API 层问题，建议王俊康确认是否需要调高表单上限或统一改走文件上传。
- 普通 PDF 真实正文解析、页码、删除/重试端到端复验尚未开始（计划 12/27–28）。
- A9 删除后原文/映射/向量不可访问，仍需在接入服务层后与王俊康、龙智森联调复测。
- 本记录只覆盖解析与分块纯函数及现有内存/API 回归，不代表真实 MySQL 或真实模型链路已通过。
