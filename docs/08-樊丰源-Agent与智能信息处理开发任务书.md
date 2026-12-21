# 樊丰源 · 智能体与待办提取开发任务书

面向聊天记录的智能体检索与待办提醒系统设计与实现 · 2026 年 12 月 21–31 日

**本轮先做**　用示例对话返回一条待核实的任务建议，保留原通知和改期证据。只有闲聊时返回空列表。

[公共规范与环境安装](03-公共开发规范.md#1-第一次拿到工程) · [接口与数据约定](02-数据库与接口协作规范.md) · [样例数据](contracts/examples.json) · [首个代码入口](../backend/app/agent/workflow.py)

个人分支 `feature/agent`。先按公共规范安装后端依赖。新增消息与提醒字段以第 02 号文档 v2 草案为准。现有 v1 调用签名以 [modules.pyi](contracts/modules.pyi) 和 [OpenAPI](contracts/openapi.json) 为准。

## 1. 现有代码入口与可复用能力

- [workflow.py](../backend/app/agent/workflow.py) 组织任务，目前直接调用固定搜索示例。[tools/search.py](../backend/app/agent/tools/search.py) 是替换搜索工具的入口。
- [analysis.py](../backend/app/agent/analysis.py) 现在只截取文本，[reports.py](../backend/app/agent/reports.py) 只生成演示模板。接入龙智森的模型提供方。新增 DDGS 等依赖先报王俊康核对。
- 不另建 HTTP 路由、向量库或文件解析器。王俊康负责认证、持久化、下载响应和 SSE，杜恩泽展示来源。

## 2. 先复测旧版基线（不计入聊天验收）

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

## 3. 聊天记录方向的实现与交接

下面的任务是本轮新增要求。开工前与接口接收人核对 v2 草案。现有示例只验证 v1 的模块连接。

1. 按问题选择检索、上下文读取、摘要或提取工具。检索用龙智森的 retrieve，原文由消息服务授权读取。群聊内容只作证据，不能按群成员的文字直接创建、修改或取消待办。

2. 从完整相关对话提取任务、负责人、地点、截止时间、原时间短语和 msg_id。相对日期按消息发送日解析。只知道日期时不要编造时刻；变更、取消或相互矛盾时附多条证据并提示核实。

3. 只向前端返回建议，用户确认后由后端保存。已有任务出现改期时返回变更建议，不自动覆盖旧任务。普通闲聊无任务时返回空数组，模型故障与无任务分开提示。

4. 生成聊天摘要和含引用的 Markdown 周报，区分已确认待办和待核实事项。保留可选公开网络补充查询，仅传用户确认的公开词，不把群聊原文传给搜索工具。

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
| 12/21 | 梳理工具范围 |
| 12/22 | 交建议 JSON 和异常样例 |
| 12/23 | 实现意图选择及提取单测 |
| 12/24 | 处理跨消息省略与相对时间 |
| 12/25 | 接入检索与授权原文工具 |
| 12/26 | 交改期、冲突、无任务案例 |
| 12/27 | 交摘要与周报导出 |
| 12/28 | 检查来源及模型故障处理 |
| 12/29 | 复测误提取、取消和隐私 |
| 12/30 | 复验演示案例和降级提示 |
| 12/31 | 交报告样例和测试记录 |

## 5. 提交前逐项验证

- [ ] 只有闲聊时无任务，缺失截止时刻先提示补充
- [ ] 改期需人工确认，旧时间和新时间均有原文可查
- [ ] 摘要含尾部消息，报告引用可定位，模型异常不产生假任务

**交付**　智能体工具、提取样例、报告示例及失败降级记录。在个人分支提交，并在 PR 写明测试模式、操作步骤、预期和实际结果。失败或未测项如实记录，请接口接收人复测。建议将新记录放入 docs/qa/agent-chat.md，保留原有基线证据。
