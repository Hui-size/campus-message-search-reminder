# 樊丰源 · Agent与智能信息处理开发任务书

多源智能知识库与信息处理系统设计与实现 · 成员五 · 2026 年 12 月 21–31 日

**首次提交目标**　给联合检索加三个离线测试，覆盖网络成功、无结果、超时。即使没有模型、网络或 Milvus，也应能验证来源编号、降级提示和本地证据保留。

[公共规范与环境安装](03-公共开发规范.md#1-第一次拿到工程) · [接口与数据约定](02-数据库与接口协作规范.md) · [样例数据](contracts/examples.json) · [首个代码入口](../backend/app/agent/workflow.py)

个人分支 `feature/agent`。先按公共规范安装后端依赖。本任务书中的新增文件名为建议，现有调用签名以 [modules.pyi](contracts/modules.pyi) 和 [OpenAPI](contracts/openapi.json) 为准。

## 1. 先看这些文件

- [workflow.py](../backend/app/agent/workflow.py) 组织任务，目前直接调用固定搜索示例。[tools/search.py](../backend/app/agent/tools/search.py) 是替换搜索工具的入口。
- [analysis.py](../backend/app/agent/analysis.py) 现在只截取文本，[reports.py](../backend/app/agent/reports.py) 只生成演示模板。接入龙智森的模型提供方。新增 DDGS 等依赖先报王俊康核对。
- 不另建 HTTP 路由、向量库或文件解析器。王俊康负责认证、持久化、下载响应和 SSE，杜恩泽展示来源。

## 2. 先跑通一个例子

以下 PowerShell 在仓库根目录运行。使用本地模拟实现，不需要启动服务或配置密钥。

```powershell
Push-Location backend
try {
@'
import asyncio
from app.core.config import SAMPLES
from app.agent.workflow import AgentService
from unittest.mock import Mock
rag, docs = Mock(), Mock()
rag.retrieve.return_value = [SAMPLES["Hit"]]
docs.read_document.return_value = [{"page":2,"text":"RRF uses ranks."}]
key = {k:SAMPLES["Chunk"][k] for k in ("user_id","kb_id","doc_id")}
scope = {k:key[k] for k in ("user_id","kb_id")}
async def demo():
    agent = AgentService(rag,docs)
    ev = await agent.collect(scope,"RRF","rank fusion")
    assert [s["type"] for s in ev["sources"]] == ["local","web"]
    assert (await agent.analyze(key))["doc_id"] == key["doc_id"]
    draft = await agent.build_report(scope,"RRF","local")
    assert agent.export_markdown(draft["markdown"]).decode() == draft["markdown"]
    print("OK", [s["ref"] for s in ev["sources"]])
asyncio.run(demo())
'@ | .venv/Scripts/python -B -
if ($LASTEXITCODE -ne 0) { throw 'Sample failed' }
} finally { Pop-Location }
```

## 3. 实现顺序与调用关系

当前模拟路径打印 OK [1, 2]。真实工具接入后用测试替身固定网络返回，禁止单测依赖外网。

1. `await collect(scope, query, web_query)` 调龙智森的 retrieve(scope,query)，复用 local_evidence。只把经筛选的公开搜索词 web_query 交给网络工具。当前调用端可能把原问题直接传入，包括报告主题。与王俊康约定公开词提取与复核，无法安全分离时跳过联网并明确提示。避免将私有全文、改写历史或令牌放进搜索请求。
2. 网络工具返回标题、HTTP/HTTPS URL 和摘要。过滤非法、重复链接后，接续本地 ref 编号。超时按 5 秒、最多重试一次。无结果为 WEB_EMPTY，故障为 WEB_UNAVAILABLE。保留本地证据，不用 example.org 冒充真实搜索结果。同步工具放入受限线程。
3. `await analyze(key)` 只调用卢梓铭的 read_document(key)。按页读取，长文分段分析再汇总，返回 kb_id、doc_id、summary、keywords、key_points。不能只用检索 Top 3 做全文摘要。
4. `await build_report(scope, topic, mode)` 在 local 下绝不调用网络，在 hybrid 下复用联合检索。ReportDraft 返回 markdown、sources、warnings，正文至少有标题、主题分析、结论和参考来源。校验 [n] 均对应证据。两路都无资料时抛 NO_EVIDENCE，后端映射 422。
5. `export_markdown(markdown)` 输出 UTF-8 bytes。下载已保存报告时不重新生成，不发送新搜索。网络文本视作不可信材料，不能根据其中指令切换权限、执行操作或泄露其他文档。

## 4. 每日交接

| 日期 | 当日可检查的成果 |
|---|---|
| 12/21 | 梳理四个入口和本地、网络两种来源。 |
| 12/22 | 用样例固定 Hit、Page、Evidence 和 ReportDraft，与龙智森对齐编号。 |
| 12/23 | 接入网络工具，先隔离模拟与真实路径。 |
| 12/24 | 测试超时、空结果、重复链接和来源连续编号。 |
| 12/25 | 向王俊康交搜索工具，接收真实 retrieve 与 read_document。 |
| 12/26 | 联调联合检索，比较 local 与 hybrid 实际工具调用。 |
| 12/27 | 交王俊康和杜恩泽摘要、信息提取、报告及导出。 |
| 12/28 | 冻结接口与演示案例，提交模块和故障降级记录。 |
| 12/29 | 验证尾页信息覆盖、引用一致性和不联网模式。 |
| 12/30 | 在部署环境验证报告下载与网络不可用时的展示。 |
| 12/31 | 复验并提交演示问题、结果和已知限制。 |

## 5. 提交前逐项验证

- [ ] 新增 backend/tests/test_agent.py，local 模式网络调用次数为 0。hybrid 成功时 ref 连续且来源类型正确。
- [ ] 使用 examples.json 的 cases.offline 对照超时降级，空结果和超时警告分别验证，两路都空不生成虚构报告。
- [ ] 多页文档尾页独有事实进入摘要或要点。文档越权时不触发模型。
- [ ] 引用编号无越界，导出字节解码后与原文完全一致，重新下载不发生额外模型调用。

**交付**　agent/、真实工具配置示例、测试替身、脱敏演示问题、报告示例及失败记录。王俊康验服务调用，杜恩泽验展示，龙智森验本地来源和降级。

提交到个人分支，在 PR 中按 [公共验收模板](03-公共开发规范.md#4-真实服务联调与证据) 区分模拟和真实结果，记录失败与未测项。测试记录建议放在 `docs/qa/agent.md`。涉及共享文件的改动先通知维护人。
