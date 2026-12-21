# 龙智森 · 组长与RAG核心开发任务书

多源智能知识库与信息处理系统设计与实现 · 成员一 · 2026 年 12 月 21–31 日

**首次提交目标**　在 `backend/tests/test_rag.py` 加入固定排名的 RRF 单测，先让两路命中同一 chunk_id 时只返回一条，并让卢梓铭和樊丰源各跑一次下方示例。

[公共规范与环境安装](03-公共开发规范.md#1-第一次拿到工程) · [接口与数据约定](02-数据库与接口协作规范.md) · [样例数据](contracts/examples.json) · [首个代码入口](../backend/app/rag/qa.py)

个人分支 `feature/rag`。先按公共规范安装后端依赖。本任务书中的新增文件名为建议，现有调用签名以 [modules.pyi](contracts/modules.pyi) 和 [OpenAPI](contracts/openapi.json) 为准。

## 1. 先看这些文件

- [indexing.py](../backend/app/rag/indexing.py) 的 MockIndex 现在只核对归属和返回数量。新增真实索引实现，保留模拟路径。
- [qa.py](../backend/app/rag/qa.py) 的 RagService 继承 MockIndex，调用 [固定分数排序](../backend/app/rag/retrieval/mock.py)。把召回、融合、重排拆进 retrieval/，保留 local_evidence 的来源格式。
- [模型协议](../backend/app/providers/models.py) 定义 embed 和 stream。你维护模型适配与公共类型，王俊康装配 Workspace、保存消息和编码 SSE。卢梓铭管理原文，樊丰源编排网络工具。
- 可选参考旧项目 milvus_search.py、bm25_search.py、hybrid_search.py、rerank_search.py、rag_core.py。只复用算法，不复制旧集合、全局语料、数组 ID、密钥或个人路径。无旧工程也可按下列参数实现。

## 2. 先跑通一个例子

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

## 3. 实现顺序与调用关系

示例打印 OK 2，证明分块能转换为带页码的来源。真实索引需要另外验证写入和删除。

1. 给卢梓铭提供 `index_documents(key, chunks) -> int` 和 `delete_document(key) -> None`。校验非空分块的归属，返回实际成功数量。使用 msks_chunks_v1、稳定 chunk_id、2048 维、FLAT/L2，首次写入前核对维度。相同 ID 重试执行 upsert。删除同时限定用户、库和文档，重复删除可安全完成。
2. 给王俊康和樊丰源提供 `retrieve(scope, query, top_k=3) -> list[Hit]`。先用 ready_chunks 得到授权范围，空库直接返回 []。Jieba 与 BM25 排除非正分，Milvus 查询前过滤用户、库、可用文档。各取 10，按 chunk_id 累加 1/(60+排名)，取前 10 进入 BGE，初始阈值 0.5。最终按有效分块回查，不能拿历史数组序号拼来源。
3. `await rewrite(question, history)` 用最近三轮有效历史补全追问。`async for part in answer_stream(question, history, evidence)` 只产出文本片段。无证据直接提示，正文只使用证据里的 ref。网络工具不接收改写后的私有上下文。
4. ModelProvider.embed 为异步，索引与 retrieve 在协议中为同步。先与王俊康确定同步客户端适配或线程桥接，避免在运行中的事件循环调用 asyncio.run。BGE 默认 CPU，按需加载复用。把网络超时和模型失败映射到约定异常，不伪造答案。
5. 作为组长，首次发布基础分支前核对忽略规则、依赖及六份文档。跟踪五个模块的 PR、缺陷和回退版本。真实服务测试通过后组织发布。

## 4. 每日交接

| 日期 | 当日可检查的成果 |
|---|---|
| 12/21 | 确认目录、模块负责人和分支，发出可用基线及依赖清单。 |
| 12/22 | 与卢梓铭、樊丰源核对 Chunk、Hit、删除语义，给出固定输入输出。 |
| 12/23 | 完成向量维度探测、BM25、RRF 和按库召回单测。 |
| 12/24 | 与卢梓铭、王俊康用真实文件验证写入、召回、删除和重排。 |
| 12/25 | 把 retrieve、rewrite、answer_stream 及测试记录交王俊康和樊丰源。 |
| 12/26 | 核对联合检索来源顺序，修复同名文件串库问题。 |
| 12/27 | 完成多轮、拒答和删除后追问回归。 |
| 12/28 | 合并五人 PR，记录冻结提交号、运行说明及未解决缺陷。 |
| 12/29 | 执行至少 10 道问题测试，逐项分派缺陷。 |
| 12/30 | 在独立环境预验收，核对演示资料与回退版本。 |
| 12/31 | 复验阻塞问题，汇总源码、部署、设计、测试和演示材料。 |

## 5. 提交前逐项验证

- [ ] 固定 A、B 两路排名均命中同一块时，只出现一个 Hit，分数等于两路贡献之和。
- [ ] 重复入库数量稳定，删除后两路均无结果，另一库同名文档仍可查。
- [ ] 至少 10 条真实记录，建议关键词 2、语义 2、追问 2、无答案 2、权限与删除各 1。逐题保存预期文档、两路排名、融合排名、重排分数、最终引用和判断。
- [ ] 模型不可用时返回明确错误。空证据不编造答案。

**交付**　RAG 与模型代码、脱敏测试集、检索结果表、接口调用说明及最终集成清单。由卢梓铭复验写删、樊丰源复验 Hit、王俊康复验流式调用。

提交到个人分支，在 PR 中按 [公共验收模板](03-公共开发规范.md#4-真实服务联调与证据) 区分模拟和真实结果，记录失败与未测项。测试记录建议放在 `docs/qa/rag.md`。涉及共享文件的改动先通知维护人。
