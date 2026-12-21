def render(topic, sources):
    lines = ["# " + topic, "", "模拟报告，仅供联调。", "", "## 参考来源"]
    for item in sources:
        lines.append(
            f"[{item['ref']}] "
            + (item["source"] if item["type"] == "local" else item["url"])
        )
    return "\n".join(lines)
