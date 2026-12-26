import asyncio
import json

import pytest

from app.agent.intelligence import _validate
from app.contracts import ContractError
from app.core.config import uid
from app.services.workspace import Workspace


def generate(lines, topic, **filters):
    w = Workspace("course")
    kb = uid()
    w.repo.kbs[kb] = {}
    source = w.inbox.create(kb, "学习群", "group", "Asia/Shanghai")["source_id"]
    w.import_chat(kb, source, "\n".join(lines))
    return asyncio.run(
        w.agent.build_report(
            w.repo.scope(kb), topic, "local", dict(source_id=source, **filters)
        )
    )


def test_reference_annotation_not_a_fact():
    records = [
        {"ref": 7, "text": "校庆延期到5月9日。"},
        {"ref": 18, "text": "地点为西门。"},
    ]

    def check(text):
        return _validate(
            json.dumps({"tasks": [], "points": [{"text": text, "refs": [7, 18]}]}),
            records,
            "聊天报告",
        ).points

    assert check("校庆延期到5月9日，地点为西门，记录7和18确认。")
    assert not check("校庆延期到5月8日，地点为西门。")
    assert not check("校庆延期到5月9日，费用18元。")


HISTORY = [
    "2020-01-01 10:00 | 林涛 | 春游集合点是东门。",
    "2020-01-02 10:00 | 陈雪 | 今天练习钢琴。",
    "2021-04-05 10:00 | 林涛 | 春游集合点改为南门。",
    "2022-12-01 09:10 | 王老师 | 春游改到北门。",
]


def test_subject_and_scope():
    draft = generate(HISTORY, "2020年与2022年春游地点变化")
    assert [r["sender"] for r in draft["sources"]] == ["林涛", "王老师"]
    assert "南门" not in draft["markdown"]
    assert "钢琴" not in draft["markdown"]
    assert "东门" in generate(HISTORY, "林涛2020年发言汇总")["markdown"]
    with pytest.raises(ContractError):
        generate(HISTORY, "2020年发言统计", start_at="2022-01-01T00:00:00+08:00")
    with pytest.raises(ContractError):
        generate(HISTORY, "天文社观测设备借用说明")


def test_summary_split_and_status():
    draft = generate(
        [
            "2025-01-01 10:00 | 王老师 | 黄组请在明天十点前提交问卷。",
            "2025-01-01 10:01 | 李明 | 交到哪里？",
            "2025-01-01 10:02 | 王老师 | 交到教务处，格式为PDF。",
            "2025-01-01 11:00 | 王老师 | 黄组已交。",
            "2025-01-01 11:02 | 王老师 | 白组请在明天十点前提交问卷。",
        ],
        "黄组和白组问卷提交进展对比",
    )
    md = draft["markdown"].split("## 参考来源")[0]
    assert "教务处" in md and "黄组已交" in md
    pending = md.split("## 待核实事项")[1]
    assert "白组" in pending and "黄组" not in pending


def test_long_text_tail_citation():
    draft = generate(
        [
            "2025-06-08 10:00 | 蒋老师 | "
            + "材料准备。" * 150
            + "取件凭证交给组长，编号为AQ-492。"
        ],
        "取件凭证办理要求",
    )
    assert "AQ-492" in draft["markdown"].split("## 参考来源")[0]
    assert any("AQ-492" in x["excerpt"] for x in draft["sources"])


@pytest.mark.parametrize(
    "topic",
    ["海洋馆门票办理与报名方式", "林涛的游泳馆年卡收费", "天文社望远镜借用统计"],
)
def test_weak_overlap_never_returns_a_general_report(topic):
    with pytest.raises(ContractError, match="相关|匹配"):
        generate(HISTORY + ["2021-06-07 09:00 | 林涛 | 参加校运会需要先报名。"], topic)


def test_range_before_event_is_a_send_time_filter():
    result = generate(
        [
            "2021-04-05 10:00 | 林涛 | 答辩时间推迟到明天。",
            "2021-05-01 10:00 | 林涛 | 答辩推迟到下周。",
        ],
        "2021年4月1日至2021年4月6日答辩变更",
    )
    assert len(result["sources"]) == 1 and "下周" not in result["markdown"]


def test_cross_slice_does_not_lose_subject():
    report = generate(
        [
            "2021-04-05 10:00 | 老师 | "
            + "字" * 493
            + "。第十二项，软件验收由林涛负责复查。交接回执编号为RG-562。"
        ],
        "软件验收分工与回执",
    )
    assert "第十二项，软件验收由林涛负责复查" in report["markdown"]
    assert "RG-562" in report["markdown"]
    assert len(report["sources"]) == 2


def test_quarter_counts_group_months_together():
    d = generate(
        [
            "2021-01-01 13:00 | 小周 | 元旦",
            "2021-03-01 13:00 | 小周 | 开学",
            "2021-04-01 09:00 | 小周 | 春日",
        ],
        "2021年按季度消息数量对比",
    )
    assert "2021 年第 1 季度：2 条" in d["markdown"]
    assert "2021 年第 2 季度：1 条" in d["markdown"]


def test_explicit_request_does_not_reappear_after_cancellation():
    d = generate(
        [
            "2025-01-01 10:00 | 老师 | 红组请明天提交报告。",
            "2025-01-01 10:10 | 老师 | 红组报告取消。",
        ],
        "红组报告进展",
    )
    assert "## 待核实事项" not in d["markdown"]
    assert "取消" in d["markdown"]
