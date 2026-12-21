# 龙智森 · RAG 核心交接与测试记录

2026-12-21 · feature/rag · 基于 3478d19。对应 [个人任务书](../04-龙智森-组长与RAG核心开发任务书.md)、[接口约定](../02-数据库与接口协作规范.md)。

## 聊天方向交接补充

6e659d1 已验证通用 RAG。下方测试保留原始结果，不能作为聊天筛选、原消息定位或待办提醒的验收证据。新增能力以 [接口设计](../02-数据库与接口协作规范.md) 为准，新测试见 [聊天 RAG 交接与实测](rag-chat.md)。

- 龙智森与卢梓铭核对 chunk_id → 有序 msg_id 映射，覆盖同名群、同名发送人和跨日期消息。
- 王俊康负责按用户和消息库校验会话与待办。杜恩泽点击引用后定位源消息，不能将 AI 对话记录当成群聊原文。
- 樊丰源把任务和时间冲突作为候选返回。确认前不能写待办，不能把模型猜测的时间当成有效通知。

## 接收分支与复测（原版 RAG）

本次只交付 feature/rag，main 仍保留基础框架。先在仓库根目录执行 `git status -sb`，保存个人改动后再同步。只想检查代码时可以直接在 GitHub 查看本分支。需要提前联调的成员在自己的功能分支上执行以下命令。

```powershell
git fetch origin
git branch --show-current
# 确认当前为自己的 feature/backend、feature/documents 或 feature/agent 分支
git merge origin/feature/rag
cd backend
.venv/Scripts/python -B -m pytest tests/test_rag.py -q -p no:cacheprovider
```

如尚未创建虚拟环境，先按 [README](../../README.md) 安装基础依赖。若合并有冲突，请与组长核对，勿用覆盖整个目录的方式解决。仅做前端的成员可继续按原契约开发。主分支合入本模块后，后续统一同步 origin/main。

| 接收人 | 在自己的分支上验证 | 回传给组长 |
|---|---|---|
| 王俊康 | 用已授权仓储注入真实服务，接通多轮回答和 SSE。验证未授权返回 404，服务异常时不写入半条回答 | 响应事件顺序、请求标识及测试结果 |
| 卢梓铭 | 同一文件重复写入后数量稳定，删除后本库查不到，另一库同名文件保留 | 入库数量、删除前后召回、失败重试结果 |
| 樊丰源 | 用 Hit 生成本地来源，追加网络来源时 ref 连续，搜索失败时保留本地证据 | 脱敏后的 sources 和 warnings |
| 杜恩泽 | 用已有接口展示引用编号、页码、摘录及无答案提示 | 前端截图或复现步骤 |

在对应 Issue 或 PR 中注明个人分支、提交号、模拟或真实模式、已通过项及阻塞点。不要附 API 密钥或私有文档。未配置真实服务时先跑离线单测，真实联调待授权后由组长统一安排。

## 模块接入

默认 Workspace 仍用原来的 RagService 模拟实现。真实入口为 [build_rag](../../backend/app/rag/real.py)，需要显式装配。不会因看到密钥就自动启用。真实问答会把问题、最近三轮历史和入选片段发送给并行云，向量化会发送待索引文本。使用前确认数据和费用授权。

- **王俊康** 在服务层加载配置并验证身份，按授权仓储构造服务，在同一个 Workspace 中将同一个 rag 实例交给 Documents、Agent 和问答路由。使用长生命周期客户端，关闭时调用 rag.index.client.close()。仓储需要支持工作线程独立数据库会话，不要跨线程共享数据库会话。现有 mock 路由里直接调用同步方法的位置，接真实实现时需移入受限线程池。
- **卢梓铭** 先持久化分块，再调用 index_documents，返回值必须等于分块数。相同 ID 可重试，部分失败由业务层标记 failed，按文档清理后重试。删除前先将文档移出 ready，再调用 delete_document。清理索引不删除业务表或原文件。
- **樊丰源** 复用 retrieve 和 local_evidence。只传授权后的 Scope。无命中为 []。联合检索中网络来源从下一个 ref 编号，外部检索词必须独立筛选，禁止直接外发含私有资料的改写问题。
- **杜恩泽** 继续消费现有 SSE 和来源格式。诊断分数仅用于后端测试，不增加页面字段。

以下片段分别嵌入已授权的异步业务函数。应用层负责配置线程并发上限、校验文档归属、标记处理状态、持久化消息和封装 SSE。

```python
import asyncio
from app.rag.real import build_rag
from app.rag.qa import local_evidence

# 应用装配时，repo 遵循 Repository 协议
rag = await asyncio.to_thread(build_rag, repo)

# 入库时，key 为 DocumentKey，chunks 为同一文档的 Chunk 列表
count = await asyncio.to_thread(rag.index_documents, key, chunks)

# 问答时，history 是已剔除失效引用的完整轮次
query = await rag.rewrite(question, history)
hits = await asyncio.to_thread(rag.retrieve, scope, query, 3)
evidence = local_evidence(hits)
async for delta in rag.answer_stream(question, history, evidence):
    yield delta

# 只在删除路径执行
await asyncio.to_thread(rag.delete_document, key)
```

向量化使用同一个提供方的同步 embed_sync 和异步 embed，无需在事件循环中嵌套 asyncio.run。默认集合 msks_chunks_v1，FLAT/L2，2048 维，稳定 UUID。写入检查归属、维度与数量。过滤用户、知识库、有效文档后查询，用 chunk_id 对齐两路结果，返回前再次核对 ready 状态。BGE 使用 CPU，单例加锁，每批 2 对，只加载本地权重。服务错误映射为 MODEL_UNAVAILABLE 或 INDEX_UNAVAILABLE。无资料直接提示，不调用生成模型。

## 复现

在 backend 目录用 Python 3.12。普通基线环境无需模型即可执行以下命令。

```powershell
.venv/Scripts/python -B -m pytest -q -p no:cacheprovider
```

真实验证使用已安装依赖的独立 Python 环境，未把旧项目路径写入源代码。需要额外的 [依赖清单](../../backend/app/rag/requirements.txt)，由后端负责人统一验证后纳入真实部署。实测环境使用 torch 2.15.0、transformers 5.24.0、PyMilvus 3.0.3、Milvus 3.0.5。准备好本地 BAAI/bge-reranker-base 快照，RERANKER_PATH 指向包含 config.json 与权重的目录。模型缓存、临时目录放在本机指定的数据盘。

以下为**可选付费验证**。先启动 Milvus，在本地未纳入 Git 的配置文件中设置 PARATERA_BASE_URL、PARATERA_API_KEY、EMBEDDING_MODEL、DEEPSEEK_MODEL 和 MILVUS_URI，或直接设置进程环境变量。命令示例使用 backend/.env。脚本只操作随机 msks_qa_ 集合，结束时删除并核验。

```powershell
python -m pip install -r app/rag/requirements.txt
$env:RAG_ENV = (Resolve-Path .env).Path
python -B tests/rag_live.py --allow-paid
```

## 推送前离线复查

本次将写入改为每批最多 128 个分块，保留全量归属预检；新增重排期间分块被修改、跨消息分片的组合引用、不同用户分块 ID 冲突等回归用例。复查包含 10 个 RAG 离线用例及 1 个后端接口测试，均通过。离线复查不调用云端，以下为此前独立真实联调的记录。

## 真实检索记录

[可复现数据与脚本](../../backend/tests/rag_live.py) 使用 5 个单分块同名文件“通知.md”。第一库 A 蓝组答辩、B 青禾奖学金、C 校园卡、D 设备维修，第二库 E 蓝组答辩。每个 ID 独立。问题 5、6 使用自制历史，9 切换到第二库，10 回第一库删除 A 后再查。

Jieba + BM25 与 GLM-Embedding-3 + Milvus 各取至多 10 条，RRF 常数 60，BGE 阈值 0.5，最终最多 3 条。表中顺序按排名，分数四舍五入至四位，短横线表示空结果。引用列为可交给模型的来源，只有第 1 题实际调用回答生成。

| 序号 | 原始问题 | 实际检索词 | 预期 | BM25 | Milvus | RRF | BGE 分数 | 入选来源 | 判断 |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 蓝组答辩地点在哪里？ | 蓝组答辩地点在哪里？ | A | A | A B C D | A B C D | A=0.9999 B=0.0000 C=0.0000 D=0.0000 | A | 通过 |
| 2 | 青禾奖学金申请截止日期是哪天？ | 青禾奖学金申请截止日期是哪天？ | B | B A | B A C D | B A C D | B=0.9998 A=0.0005 C=0.0000 D=0.0000 | B | 通过 |
| 3 | 我把校园卡弄丢了，应该去哪里报失？ | 我把校园卡弄丢了，应该去哪里报失？ | C | C | C D B A | C D B A | C=0.9948 D=0.0149 A=0.0024 B=0.0004 | C | 通过 |
| 4 | 做实验的仪器坏了要怎么报修？ | 做实验的仪器坏了要怎么报修？ | D | - | D C B A | D C B A | D=0.9932 C=0.0001 A=0.0000 B=0.0000 | D | 通过 |
| 5 | 几点开始？ | 蓝组答辩几点开始？ | A | A | A B C D | A B C D | A=0.9998 C=0.0000 B=0.0000 D=0.0000 | A | 通过 |
| 6 | 材料递交给谁？ | 青禾奖学金的材料递交给谁？ | B | B | B A C D | B A C D | B=0.9899 D=0.0001 C=0.0000 A=0.0000 | B | 通过 |
| 7 | 火星的卫星有几颗？ | 火星的卫星有几颗？ | - | - | C B D A | C B D A | B=0.0000 C=0.0000 D=0.0000 A=0.0000 | - | 通过 |
| 8 | 如何制作草莓蛋糕？ | 如何制作草莓蛋糕？ | - | - | B D C A | B D C A | B=0.0000 D=0.0000 A=0.0000 C=0.0000 | - | 通过 |
| 9 | 蓝组答辩地点在哪里？ | 蓝组答辩地点在哪里？ | E | - | E | E | E=0.9996 | E | 通过 |
| 10 | 蓝组答辩地点在哪里？ | 蓝组答辩地点在哪里？ | - | - | B C D | B C D | B=0.0000 C=0.0000 D=0.0000 | - | 通过 |

- 10 个案例的入选来源与预期一致。第 4 题仅靠向量召回找到 D。第 7、8、10 题过滤后无证据，实际触发本地拒答。
- DeepSeek-V4.1-Flash 完成第 5、6 题改写及第 1 题流式回答。第 1 题合并输出为“蓝组答辩地点为松林楼307室。[1]”，引用对应 A。其余有答案的问题未逐题生成，不能据此推断整体生成准确率。
- A 重复写入后总数为 5；删除两次后总数为 4，E 仍可查。伪造用户访问被内存仓储拒绝。测试集合已清除。
- 首次联调发现 PyMilvus 以 chunk_id 返回主键，读取 id 会失败。已修正并补两种返回格式测试。
- 限制：真实向量、重排、改写与抽样问答使用合成数据，用户与文档状态使用内存仓储。真实 MySQL 鉴权、完整 Web 与 Agent 联调、独立部署、组员交叉复测和大规模性能尚待完成。小样本不作为生产准确率。
