# 聊天解析、分块与后端接入 v2 实测记录

- 日期：2026-12-22（北京时间）
- 负责人：卢梓铭
- 分支：`feature/documents`
- 基线：`main` · `fb24aab`（PR #4 合并后，已同步最新 main）
- 代码状态：新增/修改 `backend/app/documents/`、`backend/requirements.txt`、本人测试与 QA 文档；未改共享服务层、路由、迁移和 RAG。
- 权限边界：解析与分块函数不读取登录态、不判断资源归属、不写死用户或知识库；scope 由调用方传入，鉴权仍由服务层负责。

## 1. 已执行结果

```powershell
backend/.venv/Scripts/python -B docs/contracts/check_examples.py
backend/.venv/Scripts/python -B -m pytest backend/tests/test_inbox.py backend/tests/test_contracts_v2.py backend/tests/test_chat_rag.py -q -p no:cacheprovider
backend/.venv/Scripts/python -B -m pytest backend/tests/test_documents_chat.py -q -p no:cacheprovider
backend/.venv/Scripts/python -B -m pytest backend/tests/test_documents_pdf.py -q -p no:cacheprovider
backend/.venv/Scripts/python -B -m pytest backend/tests -q -p no:cacheprovider
```

实际结果（Python 3.12.8）：

```text
OK: 30 operations, 36 models, 3 streams, 4 edge cases
18 passed, 1 warning in 1.73s
55 passed, 1 warning in 0.87s
22 passed in 0.11s
112 passed, 1 warning in 4.92s
```

第一阶段基线为 63 项通过，其中聊天测试 28 项。本次在上一轮基础上再补充 6 项回归测试后，聊天测试达到 55 项，全量达到 112 项（含 22 项 PDF/附件测试）。唯一警告是上游 Starlette 对 TestClient/httpx 的弃用提示，与本模块无关。

PDF 解析、异常与页码的详细记录见 [documents-pdf.md](documents-pdf.md)；模块用法、错误码和接入边界见 [documents-parsing.md](../documents-parsing.md)。

## 2. 解析边界

| 用例 | 输入 | 预期 | 实际 |
|---|---|---|---|
| 课程群五条 | `tests/chat-demo.txt` | 5 条、seq 1–5、顺序不变、+08:00 | 通过 |
| 坏行 | 第 2 行 `2026-02-30 09:01` | 错误含“第 2 行”和日期原因 | 通过 |
| 只有日期没有时间 | 第 1 行只写日期、没有时分 | 错误含“第 1 行”和“时间格式” | 通过 |
| BOM | 首行前加 `\ufeff` | 与无 BOM 结果完全一致 | 通过 |
| CRLF | 全文改为 `\r\n` | 与 LF 结果完全一致 | 通过 |
| 正文竖线 | 正文中间含半角竖线 | 正文保留原竖线 | 通过 |
| 多行续文 | 下一行 `补充` | 第一行保留竖线，第二行为续文 | 通过 |
| 多条续文 | 多行普通文字，中间有空行，末行含竖线 | 全部保留在同一条正文 | 通过 |
| 年份开头续文 | 续文为“2026年12月28日前提交…” | 不误判为新记录，保留在原正文 | 通过 |
| 日期开头但只有一个竖线 | 续文含“2026-12-29 之前完成… \| 负责人…” | 日期后是自然语言，作为续文保留 | 通过 |
| 日期开头且带两个竖线 | 续文为“2026-12-28 提交材料 \| 负责人… \| 备注…” | 时间栏含文字，仍作为续文保留 | 通过 |
| 日期开头含数字说明 | 续文为“2026-12-28 3日内提交材料 \| 负责人… \| 备注…” | 不是纯时间字段，仍作为续文保留 | 通过 |
| 时间形状记录字段不足 | 第 2 行 `2026-12-21 09:01 \| 李老师` | 422，第 2 行应为三栏记录 | 通过 |
| 非法时分记录 | 第 2 行 `2026-12-21 09:xx \| 李老师 \| 明天开会` | 422，第 2 行时间格式错误 | 通过 |
| 冒号后字母 O | 第 2 行 `2026-12-21 09:0O \| 李老师 \| 明天开会` | 422，第 2 行时间格式错误 | 通过 |
| 冒号后普通字母 | 第 2 行 `2026-12-21 09:ab \| 李老师 \| 明天开会` | 422，第 2 行时间格式错误 | 通过 |
| 缺冒号紧凑时间 | 第 2 行 `2026-12-21 0901 \| 李老师 \| 明天开会` | 422，第 2 行时间格式错误 | 通过 |
| 点号分隔时间 | 第 2 行 `2026-12-21 09.01 \| 李老师 \| 明天开会` | 422，第 2 行时间格式错误 | 通过 |
| 仅小时无分钟 | 第 2 行 `2026-12-21 09 \| 李老师 \| 明天开会` | 422，第 2 行时间格式错误 | 通过 |
| 非标准日期记录 | `2026/12/23 09:00` 或 `2026年12月23日 09:00` | 第 1 行时间格式错误 | 通过 |
| 首行缺时间 | 首行以竖线开头、三栏齐全 | 第 1 行缺少发送时间 | 通过 |
| 第二条空时间栏 | 上一条发送人已出现，下一行时间栏为空 | 第 2 行缺少发送时间 | 通过 |
| 第二条占位时间 | 未知/时间未知/--/N/A 等占位符 + 已出现发送人 | 第 2 行缺少发送时间 | 通过 |
| 新发送人 + 明确占位符 | 未知 + 新发送人 + 正文 | 仍报第 2 行缺少发送时间 | 通过 |
| 表格续文 | 二列/三列 Markdown 表格行（竖线开头和结尾） | 作为续文原样保留 | 通过 |
| 空时间栏 + 新发送人 | `\| 李老师 \| 明天下午开会`，无尾部竖线 | 422，第 2 行缺少发送时间 | 通过 |
| 空发送人 | 时间与正文齐全、发送人为空 | 错误含“第 1 行”和发送人原因 | 通过 |
| 重复短句 | 两条 `收到` | 两条都保留，seq 分别为 1、2 | 通过 |
| 空文件 | 仅空行 | `EMPTY_FILE` | 通过 |
| 2 MiB 上限 | 文件上传超过 2 MiB | 413 `FILE_TOO_LARGE` | 通过 |

### 2.1 缺失时间判定策略

聊天格式本身没有强类型分隔，必须区分“坏记录”和“正常多行续文”。本轮采用以下可解释规则：

1. 首行不是日期开头：直接报第 1 行缺少发送时间。
2. 日期后出现竖线，且前缀剩余部分满足以下任一条件时视为记录意图并校验字段：`HH:`/`HH：` 开头（冒号后可含任意异常字符）；或只由时间相关字符组成（数字、冒号、点号、时/点/分/秒、`h/H`、`x/X`）并至少含数字或冒号。因此 `0901`、`09.01`、`09`、`09:xx`、`09:0O`、`09:ab` 等格式错误都会报告准确行号；含普通文字的日期开头续文不会命中。
3. 仅日期且至少出现两个竖线：也视为记录意图，用于识别缺时分的记录。
4. 后续行显式写着“未知 / 未知时间 / 时间未知 / -- / — / N/A / null / none”，或时间栏为空且整体是非表格的三栏结构：直接报缺时间，不依赖发送人是否出现过。
5. 完整 Markdown 表格行（首尾都有竖线，如 `| 项目 | 说明 |`、`| 截止 | 28 日 |`）优先作为续文保留；日期后接自然语言的说明行也继续作为续文。
6. 不以记录意图开头且不是明显缺时间记录的其它行：一律作为上一条消息的续文追加，保留原始空白和竖线。

已知取舍：纯文本格式无法覆盖所有歧义。当前以“完整 Markdown 表格必须首尾都有竖线”为结构约束；像 `| 李老师 | 明天下午开会` 这样缺少尾部竖线的三栏结构会被视为缺时间记录。若后续需要支持无尾部竖线的表格，应由导入模板或前端提供明确的格式标识。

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

## 4. 接入说明

### 4.1 交给王俊康/龙智森的接入步骤

1. 解析后为每条消息补上 `user_id`、`kb_id`、`source_id`、`doc_id`、`msg_id`，再调用 `plan_chat_chunks(rows, source_name=群名, config=...)`。
2. 服务层为每个 `ChatChunkPlan` 分配 `chunk_id`；重试时可使用 `chunk_key` 查回原 ID，避免重复索引。
3. 落库时 `chunks` 取 `text`、`chunk_index`；`chunk_messages` 至少取每条映射的 `msg_id`、`position`。
4. 生成引用时，多消息块逐条使用映射的 `excerpt`；长消息段使用该段的 `excerpt`。这样按发送人筛选不会泄漏其他人的正文。
5. 当前 `chunk_messages` 表没有 `body_start/body_end`、`chunk_start/chunk_end` 列；如需把精确偏移持久化，请由王俊康评估迁移，纯函数已经提供这四个值。
6. 本模块不鉴权；调用前必须先校验 `scope == repo.scope(kb_id)`、来源属于该库，不能依赖本模块做权限判断。

### 4.2 当前服务层回归证据

以下用例在同步最新 `main` 后已全部通过，证明**现有**“每条消息切 500 字、position=0”路径的重试、删除和 A9 行为没有因本轮解析器改动而回归：

| 项目 | 用例 | 已验证行为 | 结果 |
|---|---|---|---|
| 索引失败重试 | `test_inbox.py::test_retry_after_chat_index_failure` | 首次注入 `INDEX_UNAVAILABLE` 后文档 failed、消息不可见；重试复用同一组 chunk ID；成功后 5 条可读；再次重试 409 | 通过 |
| 持久化重试/中断恢复 | `test_persistent.py::test_retry_and_interrupted_recovery` | 失败批次可重试，遗留 indexing 在启动恢复中标记 `INTERRUPTED` 并允许再次重试 | 通过 |
| 删除与 A9 | `test_inbox.py::test_confirmation` | 删除批次后聊天消息为空、已确认待办保留并 `source_missing=true`、旧证据不能重新确认 | 通过 |
| 删除与 A9（SQLite 重启） | `test_persistent.py::test_full_contract_restart_and_cleanup` | 重启后数据仍在；删除来源后历史与报告替换为“聊天来源已删除”，新确认返回 `EVIDENCE_EXPIRED`，独立新群仍可导入 | 通过 |
| 文档模块接入验收 | `test_documents_chat.py::test_import_retry_delete_and_a9_evidence_expiry` | 解析后导入、首次索引失败不可见、重试复用同一组 chunk、删除后不可召回、旧证据返回 `EVIDENCE_EXPIRED` | 通过 |
| 契约回归 | `test_api.py::test_contract` | 30 个操作与 OpenAPI 契约一致 | 通过 |

### 4.3 尚未完成的接入点

- `services/inbox.py` 与 `services/persistent.py` 目前仍是旧的逐条 500 字切分、`position=0`，尚未调用 `plan_chat_chunks()`。
- 如果直接把多消息块写进现有表，服务层会用整个 `chunk.text` 作为每条引用的 `excerpt`，按发送人筛选时可能把同块其他发送人的正文带进引用。这是**不能直接上线**的阻塞点。
- 推荐由王俊康评估二选一：
  1. 给 `chunk_messages` 增加偏移/摘录字段，服务层按映射取 `excerpt`；
  2. 或在服务层按块内消息顺序和原文长度重建每条摘录，不依赖新增列。
- 在上述任一方案完成前，保持现有逐条切分路径是安全的回退方式；本模块的纯函数和测试已准备好，接入后可复用。
- 跨用户、跨库、跨来源的拒绝逻辑只在纯函数层校验输入一致性；真正的归属鉴权仍必须在服务层完成，不能依赖本模块。

## 5. 未完成与风险

- 尚未把 `plan_chat_chunks()` 接入 `services/inbox.py` 或 `services/persistent.py`，避免与王俊康的改动冲突；当前线上路径仍是旧的“每条消息 500 字、position=0”实现。
- A9 已在现有服务路径和 SQLite 重启场景通过；接入新分块后需要再跑一次同一组用例，重点检查多消息块的引用摘录不串人。
- 普通 PDF 已完成真实正文与页码解析，空白/扫描/损坏/加密异常均有测试，详见 [documents-pdf.md](documents-pdf.md)。
- 本记录只覆盖解析与分块纯函数及现有内存/API/SQLite 回归，不代表真实 MySQL、对象存储或真实模型/向量链路已通过。
- `pypdf==6.1.1` 是新依赖，需王俊康统一锁定并更新部署说明。

## 6. 复验命令

合并后已统一聊天导入上限。网页将粘贴内容按 UTF-8 原样发送，避免表单换行转换增加字节数。接口仍接受 `text` 或 `file`，正好 2 MiB（2,097,152 字节）允许导入，超过时网页提示分批，直接调用接口返回 413 和 `FILE_TOO_LARGE`。普通附件上限不变。

```powershell
backend/.venv/Scripts/python -B -m pytest backend/tests/test_chat_boundaries.py -q -p no:cacheprovider
backend/.venv/Scripts/python -B -m pytest backend/tests/test_documents_chat.py -q -p no:cacheprovider
backend/.venv/Scripts/python -B -m pytest backend/tests/test_inbox.py -q -p no:cacheprovider
backend/.venv/Scripts/python -B -m pytest "backend/tests/test_persistent.py::test_retry_and_interrupted_recovery" "backend/tests/test_persistent.py::test_full_contract_restart_and_cleanup" -q -p no:cacheprovider
backend/.venv/Scripts/python -B -m pytest backend/tests -q -p no:cacheprovider
```
