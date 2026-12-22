# 普通 PDF 解析与附件切分 v2 实测记录

- 日期：2026-12-22（北京时间）
- 负责人：卢梓铭
- 分支：`feature/documents`
- 基线：`main` · `fb24aab`（PR #4 合并后）
- 改动范围：`backend/app/documents/`、本人测试、`backend/requirements.txt`、本记录
- 权限边界：解析器不读取登录态、不判断用户/知识库归属，也不写死任何用户或资源 ID；scope 与鉴权仍由服务层持有。

## 1. 结论

普通带文字层 PDF 已改为使用 `pypdf==6.1.1` 按页提取真实正文，并返回 PDF 内的真实页码。TXT、Markdown 继续按 UTF-8 读取。空白 PDF、扫描件（只有图像没有文字层）、损坏 PDF 和需要打开密码的 PDF 都会明确失败，不再返回“模拟 PDF 片段”。

附件切分同步修正为每 500 个字符一块、块间无重叠，并保留页码。第一阶段的聊天解析与分块纯函数没有回归。模块用法、错误码和接入边界见 [documents-parsing.md](../documents-parsing.md)。

## 2. 解析规则

| 场景 | 输入 | 预期结果 | 实测 |
|---|---|---|---|
| 两页文字 PDF | 第 1、2 页各有文字 | 返回 `page=1/2` 与对应正文 | 通过 |
| 中间空白页 | 三页，第 2 页无文字 | 跳过第 2 页，保留 `page=1/3` | 通过 |
| 空白 PDF | 只有空白页，无文字层 | `NO_TEXT` | 通过 |
| 扫描件（模拟） | 页面只有矩形图形，无文字 | `NO_TEXT` | 通过 |
| 零页面 PDF | 合法 PDF 结构但没有页面 | `NO_TEXT` | 通过 |
| 空字节 | 上传内容为空 | `EMPTY_FILE` | 通过 |
| 非 PDF 内容 | `.pdf` 扩展名但无 `%PDF-` 头 | `PARSE_FAILED`，提示文件头错误 | 通过 |
| 截断/损坏 PDF | 只有 `%PDF-` 头的坏文件 | `PARSE_FAILED` | 通过 |
| 需要打开密码 | 设置非空 user password | `PARSE_FAILED`，提示已加密 | 通过 |
| 仅权限密码 | user password 为空、owner password 非空 | 正常读取正文 | 通过 |
| 页数超限 | 超过 2000 页 | `PARSE_FAILED` | 通过（monkeypatch 边界） |
| UTF-8 BOM TXT | 首部带 BOM | `page=None`，正文去掉 BOM | 通过 |
| Markdown | 标题、空行、列表 | `page=None`，正文原样保留 | 通过 |
| 非法 UTF-8 | TXT/Markdown 含 `0xff` | `PARSE_FAILED`，提示 UTF-8 | 通过 |
| 空白文本 | 空字节或仅空格/制表符 | `NO_TEXT` | 通过 |
| 501 字符附件 | 单页 501 字符 | 切成 500 + 1，无重叠，页码不变 | 通过 |
| 多页切分 | 第 1 页 501 字符，第 2 页 1 字符 | `chunk_index=0/1/2`，页码 `1/1/2` | 通过 |
| 空白页切分 | 第 1 页空白，第 2 页有正文 | 只为第 2 页生成块 | 通过 |

## 3. 实现说明

1. `backend/app/documents/parsers/pdf.py`
   - 在文件开头 1 KiB 内检查 `%PDF-` 头；
   - 使用 `pypdf.PdfReader` 逐页调用 `extract_text()`；
   - 返回 `{"page": 真实页码, "text": 正文}`，空页跳过但不重新编号；
   - 单页解析异常会带上页码，整体返回 `PARSE_FAILED`；
   - PDF 最大 2000 页，避免异常文件占满内存和 CPU；
   - `clean_text()` 只统一换行、去掉行尾空白和连续空行，不改写正文内容；
   - 加密文件只尝试空密码：仅权限密码（空打开密码）可读，需要打开密码的文件明确失败，不猜测密码。
2. `backend/app/documents/parsers/mock.py`
   - 保留原文件名以兼容现有调用方；
   - `.pdf` 分派到 `parse_pdf()`；
   - TXT/Markdown 使用严格 `utf-8-sig`，非法编码不再用替换字符静默吞掉；
   - 空正文返回 `NO_TEXT`。
3. `backend/app/documents/splitter.py`
   - 原实现按 400 字符前进却切 500 字符，存在 100 字符重叠；
   - 现统一 `CHUNK_SIZE = 500`，步长与切片长度一致，块间无重叠；
   - `chunk_index` 跨页连续，页码沿用解析结果。
4. `backend/requirements.txt`
   - 新增 `pypdf==6.1.1`，需由后端负责人统一锁定并写入部署说明。

## 4. 测试执行

在仓库根目录执行：

```powershell
backend/.venv/Scripts/python -B docs/contracts/check_examples.py
backend/.venv/Scripts/python -B -m pytest backend/tests/test_documents_pdf.py -q -p no:cacheprovider
backend/.venv/Scripts/python -B -m pytest backend/tests/test_documents_chat.py -q -p no:cacheprovider
backend/.venv/Scripts/python -B -m pytest backend/tests -q -p no:cacheprovider
```

实际结果（Python 3.12.8，pypdf 6.1.1）：

```text
OK: 30 operations, 36 models, 3 streams, 4 edge cases
22 passed in 0.11s
49 passed, 1 warning in 0.78s
106 passed, 1 warning in 4.80s
```

唯一警告仍是上游 Starlette `TestClient`/`httpx` 的弃用提示，与本模块无关。

新增的 PDF 集成用例还覆盖了 `Workspace.process()` 的真实附件链路：三页 PDF 解析后状态为 `ready`，读取结果页码为 `1/3`；空白 PDF 状态为 `failed`、`error_code=NO_TEXT`，且不会产生可检索分块。

## 5. 未覆盖与风险

- 不做 OCR：扫描件、图片型 PDF 返回 `NO_TEXT`，需在上层提示用户换文件或后续单独接入 OCR。
- 不猜测密码：设置打开密码的 PDF 无法解析，需用户先解密。
- `pypdf` 的正文提取质量取决于源 PDF 的文字层和字体编码；复杂排版可能需要后续做版面清洗。
- 2000 页是硬上限；超过时返回 `PARSE_FAILED`，不会截断后假装成功。
- 附件上传上限仍是 20 MiB，聊天文本上限仍是 2 MiB。
- 本记录只覆盖本地 mock/内存链路和 SQLite 回归，不代表真实 MySQL、对象存储或真实向量库链路已通过。
- 新依赖 `pypdf` 需要王俊康在统一依赖和部署镜像中确认；若暂不允许新增依赖，应回退本次 PDF 接入，而不是恢复模拟正文。

## 6. 复验命令

接口接收人可只跑与 PDF 相关的用例：

```powershell
backend/.venv/Scripts/python -B -m pytest backend/tests/test_documents_pdf.py -q -p no:cacheprovider
```

建议再跑一次全量，确认聊天解析、重试、删除和 A9 场景没有回归：

```powershell
backend/.venv/Scripts/python -B -m pytest backend/tests -q -p no:cacheprovider
```
