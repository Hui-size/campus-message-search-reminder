# 文档解析与聊天分块开发说明

- 负责人：卢梓铭（`feature/documents`）
- 适用模块：`backend/app/documents/`
- 权限边界：本模块只接收调用方传入的 `scope` 和文件字节，不读取登录态、不判断用户/知识库/来源归属，也不写死任何用户、库、文档或来源 ID。鉴权必须在服务层完成。

## 1. 支持格式

| 格式 | 入口 | 结果 |
|---|---|---|
| PDF（带文字层） | `parse(name, data)` → `parse_pdf(data)` | 按真实页码返回 `{"page": 页码, "text": 正文}`，空页跳过但不重排页码 |
| TXT | `parse(name, data)` | 严格按 UTF-8（允许 BOM）解码，`page=None` |
| Markdown | `parse(name, data)` | 同 TXT，保留标题、空行和列表原文，`page=None` |

不支持的场景会抛出 `ContractError`，由服务层把文档状态置为 `failed` 并记录 `error_code`：

| 错误码 | 触发条件 |
|---|---|
| `EMPTY_FILE` | 上传内容为空 |
| `NO_TEXT` | PDF 无页面、无文字层（扫描件/空白页），或 TXT/MD 只有空白 |
| `PARSE_FAILED` | PDF 文件头错误、结构损坏、需要打开密码、页数超过 2000，或 TXT/MD 不是 UTF-8 |
| `FILE_TOO_LARGE` | 附件超过 20 MiB（服务层校验） |

PDF 使用 `pypdf==6.1.1`。只尝试空密码解密：仅有权限密码的 PDF 可以读取；设置了打开密码的 PDF 明确失败，不猜测密码。本模块不做 OCR。

## 2. 聊天文本格式

```text
YYYY-MM-DD HH:MM | 发送人 | 正文
```

- 时间按 `Asia/Shanghai`（UTC+8）解释，必须精确到分钟。
- 正文可以包含半角竖线，只按前两个竖线切分。
- 不以“记录意图”开头的行，作为上一条消息的续文追加，保留原始空白和竖线。
- 首行必须是记录行；首行缺失时间会报第 1 行错误。
- 日期后跟疑似时间字段且出现竖线时，视为记录意图并进入字段校验。`HH:` 或 `HH：` 开头的片段即使冒号后含异常字符（如 `09:0O`、`09:ab`）也先按时间意图处理；其余疑似时间字段需由时间相关字符组成，包括紧凑数字 `0901`、点号分隔 `09.01`、仅小时 `09`、非法时分 `09:xx`、`9时30分` 等形式。字段不足或时间非法均报告对应行号，不再吞并为续文。
- 仅日期且至少出现两个竖线时也视为记录意图，用于识别 `2026-12-23 | 张 | 正文` 这类缺时分记录。
- 后续行时间栏为“未知 / 时间未知 / -- / — / N/A / null / none”等占位符，或时间栏为空且整体是非表格的三栏结构时，按缺时间记录报错；该判断不依赖发送人是否出现过。
- 完整 Markdown 表格行（首尾都有竖线，如 `| 项目 | 说明 |`、`| --- | --- |`）优先保留为正文续文，不按缺时间记录处理。
- 日期后接自然语言或数字说明的续文不会被误判，例如 `2026年12月28日前提交`、`2026-12-29 之前完成电子版 | 负责人：王五`、`2026-12-28 提交材料 | 负责人：王五 | 备注：纸质版`、`2026-12-28 3日内提交材料 | 负责人：王五`。
- 空发送人、发送人超过 255 字符、日期无效、时间格式错误都会返回带行号和原因的 `VALIDATION_ERROR`。

### 示例

```text
2026-12-23 09:00 | 张老师 | 汇总：
| 项目 | 说明 |
| 截止 | 28 日 |
2026年12月28日前提交纸质材料。
2026-12-24 09:00 | 林同学 | 收到
```

上例得到两条消息：第一条正文包含表格和三行续文；第二条是林同学的“收到”。

## 3. 附件切分

`split(key, source, pages)` 按页、每 `CHUNK_SIZE=500` 个字符切分，块间不重叠，`chunk_index` 跨页连续。没有文字的页不产生块，但不会改变其他页的页码。

## 4. 聊天分块纯函数

`plan_chat_chunks(rows, source_name, config)` 位于 `backend/app/documents/chat_chunker.py`：

- 只接受同一 `user_id`、`kb_id`、`source_id`、`doc_id` 的批次；跨批次直接拒绝。
- 按 `sent_at`、`seq` 排序；普通短消息可共享块，`position` 从 0 递增。
- 超长消息按 `max_chars` 拆成多个块，仍关联同一 `msg_id`。
- 每条映射提供 `excerpt`、原文 `body_start/body_end`、块内 `chunk_start/chunk_end`、`position`、`is_partial`。
- 默认参数：`max_chars=500`、`max_messages=8`、`gap_seconds=1800`、`separator="\n"`；上线前需与后端和 RAG 负责人确认。
- 函数不生成 `chunk_id`；服务层可用稳定的 `chunk_key` 在重试时复用 ID。

当前共享服务层仍使用旧的“每条消息切 500 字、`position=0`”路径，尚未调用 `plan_chat_chunks()`。接入前需要解决多消息块的引用摘录问题：不能把整块文本当作每条消息的 `excerpt`，否则按发送人筛选可能泄漏同块其他人的正文。建议由后端评估增加摘录/偏移列，或在服务层按映射重建摘录。

## 5. 接入与重试验收

- 索引失败：文档状态为 `failed`、`error_code=INDEX_UNAVAILABLE`，失败批次的消息不可检索；重试复用同一组分块 ID，成功后状态为 `ready`。
- 删除清理：删除批次后原消息不可召回，旧证据返回 `EVIDENCE_EXPIRED`，已确认待办保留并标记 `source_missing=true`。
- 上述行为由 `backend/tests/test_inbox.py`、`backend/tests/test_persistent.py` 和 `backend/tests/test_documents_chat.py::test_import_retry_delete_and_a9_evidence_expiry` 覆盖。

## 6. 测试命令

```powershell
backend/.venv/Scripts/python -B -m pytest backend/tests/test_documents_chat.py -q -p no:cacheprovider
backend/.venv/Scripts/python -B -m pytest backend/tests/test_documents_pdf.py -q -p no:cacheprovider
backend/.venv/Scripts/python -B -m pytest backend/tests -q -p no:cacheprovider
```
