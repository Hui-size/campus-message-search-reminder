# 龙智森 · 组长与消息检索开发任务书

面向聊天记录的智能体检索与待办提醒系统设计与实现 · 2026 年 12 月 21–31 日

**本轮先做**　用同名群、同名发送人和两次改期通知做检索测试。确认过滤在两路召回前生效，引用能还原原始消息。

[公共规范与环境安装](03-公共开发规范.md#1-第一次拿到工程) · [接口与数据约定](02-数据库与接口协作规范.md) · [样例数据](contracts/examples.json) · [首个代码入口](../backend/app/rag/qa.py)

个人分支 `feature/rag`。先按公共规范安装后端依赖。先读第 02 号文档的五人分工和交接点。v2.0.0 的模块签名及字段以 [modules.pyi](contracts/modules.pyi) 和 [OpenAPI](contracts/openapi.json) 为准。

## 1. 现有代码入口与可复用能力

- [indexing.py](../backend/app/rag/indexing.py) 的 MockIndex 现在只核对归属和返回数量。新增真实索引实现，保留模拟路径。
- [qa.py](../backend/app/rag/qa.py) 的 RagService 继承 MockIndex，调用 [固定分数排序](../backend/app/rag/retrieval/mock.py)。把召回、融合、重排拆进 retrieval/，保留 local_evidence 的来源格式。
- [模型协议](../backend/app/providers/models.py) 定义 embed 和 stream。你维护模型适配与公共类型，王俊康装配 Workspace、保存消息和编码 SSE。卢梓铭管理原文，樊丰源编排网络工具。
- 当前真实实现见 [real.py](../backend/app/rag/real.py) 和 [联调记录](qa/rag.md)。可选参考旧项目 milvus_search.py、bm25_search.py、hybrid_search.py、rerank_search.py、rag_core.py。只复用算法，不复制旧集合、全局语料、数组 ID、密钥或个人路径。无旧工程也可按下列参数实现。

## 2. 先复测旧版基线（不计入聊天验收）

以下 PowerShell 在仓库根目录运行。使用本地模拟实现，不需要启动服务或配置密钥。

```powershell
Push-Location backend
try {
@'
from app.core.config import SAMPLES
from app.db.memory import MemoryRepository
from app.rag.qa import RagService, local_evidence
c = SAMPLES["Chunk"].copy()
repo = MemoryRepository("qa")
c["user_id"] = repo.user["user_id"]
repo.kbs[c["kb_id"]] = {}
repo.docs[c["doc_id"]] = dict(c, status="ready")
key = {k: c[k] for k in ("user_id","kb_id","doc_id")}
repo.begin_index(key, [c])
rag = RagService(repo)
assert rag.index_documents(key, [c]) == 1
repo.docs[c["doc_id"]]["status"] = "ready"
hits = rag.retrieve(repo.scope(c["kb_id"]), "RRF")
assert local_evidence(hits)["sources"][0]["chunk_id"] == c["chunk_id"]
print("OK", hits[0]["chunk"]["page"])
'@ | .venv/Scripts/python -B -
if ($LASTEXITCODE -ne 0) { throw 'Sample failed' }
} finally { Pop-Location }
```

## 3. 聊天记录方向的实现与交接

聊天检索按 v2 接口实现。[聊天实测与交接](qa/rag-chat.md) 包含 10 个用例、来源映射和异步调用示例。

1. 复用 feature/rag 上的真实 RAG，保留模拟入口。先与王俊康确定按权限查询原消息、按消息 ID 回查上下文的仓储接口，与卢梓铭对齐 chunk_id 和原消息的有序映射。

2. 扩展 retrieve 的可选 filters，兼容原签名。把会话、发送人、时间条件下推到 BM25 语料和 Milvus 候选范围。混合块内有不匹配的消息时，只用匹配正文计算文本相关性，另行取授权上下文。对比无过滤时的旧文档用例。

3. 同一任务的变更要连同旧通知返回。按原始时间和会话顺序组织证据，不能只按相似度取第一条。无法确认是否同一任务时交智能体提示核对。回答带可点击的消息引用，删除后复查有效性。

4. 向王俊康交异步调用示例，向樊丰源交带引用的结果，向杜恩泽交定位字段。准备至少 10 个聊天用例，另行记录旧版 10 题结果，组织冻结、合并和复验。

测试会话为“软件工程课程群”，时区 Asia/Shanghai。每行依次为时间、发送人和消息正文，字段间用半角竖线分隔。

```text
2026-12-21 10:00 | 张老师 | 蓝组请在本周五 17:00 前提交项目报告。
2026-12-21 10:02 | 林同学 | 交到哪里？
2026-12-21 10:03 | 张老师 | 交到学习通，格式为 PDF。
2026-12-22 09:00 | 张老师 | 蓝组报告改到 12 月 28 日 18:00 截止，提交方式不变。
2026-12-22 09:01 | 林同学 | 收到，谢谢老师。
```

提问“老师让蓝组交的那个文件，最后什么时候交，交到哪？”预期回答为“项目报告改至 12 月 28 日 18:00 前提交，PDF 格式，交到学习通。”可定位第 1、3、4 条消息。原定时间为 12 月 25 日 17:00，需显示变更依据。用户选择 12 月 28 日 17:00 提醒并确认后，只生成一条待办。

## 4. 每日交接

| 日期 | 当日成果 |
|---|---|
| 12/21 | 核对已交付 RAG 与新范围 |
| 12/22 | 确定过滤参数与来源结构 |
| 12/23 | 实现按会话、发送人和日期筛选 |
| 12/24 | 验证原文入库与双路召回 |
| 12/25 | 打通多轮追问及原文定位 |
| 12/26 | 验证通知变更和缺失时间 |
| 12/27 | 联调提取、引用与删除 |
| 12/28 | 汇总 PR，冻结核心功能 |
| 12/29 | 执行 10 条聊天检索用例 |
| 12/30 | 独立环境预验收，核对回退版本 |
| 12/31 | 汇总成果、复验并演示 |

## 5. 提交前逐项验证

- [x] 同名群不串库，时间边界准确，能找到模糊描述对应的通知
- [x] 改期展示两条依据，删除后原消息不可再命中
- [x] 10 条新增用例记录输入、命中、重排、引用、预期与实际

**交付**　RAG 代码、接口样例、检索记录、集成清单及演示说明。在个人分支提交，并在 PR 写明测试模式、操作步骤、预期和实际结果。失败或未测项如实记录，请接口接收人复测。建议将新记录放入 docs/qa/rag-chat.md，保留原有基线证据。
