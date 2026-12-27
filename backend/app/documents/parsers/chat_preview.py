"""Transient chat preview. No persistence or inferred absolute timestamps without review."""
import csv
import io
import json
import re
import zipfile
from datetime import date, datetime, time, timedelta

from app.contracts import ContractError
from app.documents.parsers.chat import SHANGHAI

DAY = r"(?:\d{4}[-/.年])?\d{1,2}[-/.月]\d{1,2}日?|今天|昨天|前天|(?:星期|周)[一二三四五六日天]"
CLOCK = r"(?:早上|上午|凌晨|中午|下午|晚上)?\s{0,3}\d{1,2}[:：]\d{2}(?:[:：]\d{2})?"
STAMP = rf"(?:{DAY})(?:[ T]{{0,5}}{CLOCK})?|{CLOCK}"
TOKEN = rf"[\[【]?(?P<stamp>{STAMP})[\]】]?"
FIRST = re.compile(rf"^{TOKEN}(?:\s+|(?<=[\]】])|$)")
LAST = re.compile(rf"^(.{{1,255}}?)(?:\s+|(?=[\[【])){TOKEN}(?:(?:\s*[:：]\s*|\s+)(.*))?$")
LABEL = re.compile(r"^([^:：|\t]{1,255})[:：]\s*(.*)$")
TOPIC = re.compile(r"^(?:https?|ftp|备注|注意|注意事项|通知|要求|地点|时间|链接|附件|作业|截止时间|提交方式|提交时间|提交要求|课程名称|会议地点|内容|正文|提醒|说明|地址|日期|第?\d+)$", re.I)
MAX_ROWS = 10000


def invalid(msg):
    raise ContractError("VALIDATION_ERROR", msg)


def timestamp(raw, today):
    raw = raw.strip().replace("：", ":")
    if not raw:
        return "", ""
    match = re.fullmatch(rf"(?:(?P<day>{DAY})[ T]{{0,5}})?(?P<clock>{CLOCK})?", raw)
    if not match:
        invalid(f"无法识别时间「{raw[:40]}」")
    day, clock = match.groups()
    try:
        if day in ("今天", "昨天", "前天"):
            day = today - timedelta(days=("今天", "昨天", "前天").index(day))
        elif day and day.startswith(("周", "星期")):
            day = today - timedelta(days=(today.weekday() - "一二三四五六日".index(day[-1].replace("天", "日"))) % 7)
        elif day:
            parts = list(map(int, re.findall(r"\d+", day)))
            day = date(*([today.year] + parts if len(parts) == 2 else parts))
        if clock:
            h, m, *s = map(int, re.findall(r"\d+", clock))
            if re.match(r"[^\d\s]", clock):
                if h > 12:
                    raise ValueError
                if clock.startswith(("下午", "晚上", "中午")) and h < 12:
                    if not clock.startswith("中午") or h < 6:
                        h += 12
                elif clock.startswith(("上午", "凌晨", "早上")) and h == 12:
                    h = 0
            clock = time(h, m, s[0] if s else 0).strftime("%H:%M")
    except ValueError:
        invalid(f"日期或时间无效「{raw[:40]}」")
    return day.isoformat() if day else "", clock or ""


def record(sender, body, stamp, today, shared=""):
    day, clock = timestamp(stamp, today)
    return dict(sender=sender.strip(), body=body.strip(), date=day or shared,
                time=clock, original=stamp)


def split_label(line):
    m = LABEL.match(line)
    if not m or TOPIC.fullmatch(m[1].strip()) or m[2].startswith("//"):
        return None
    # Only inspect the candidate separator. "请在16:30前" is body text,
    # while "小王:16:30可以吗" still has a genuine sender before the clock.
    if re.search(r"(?<!\d)(?:[01]?\d|2[0-3])$", m[1]) and re.match(r"[0-5]\d(?!\d)", m[2]):
        return None
    return m[1].strip(), m[2]


def pasted(text, today):
    rows, lines = [], []
    shared = pending = ""

    def finish():
        if rows:
            rows[-1]["body"] = "\n".join(lines).strip()
        lines.clear()

    source = text.splitlines()
    for index, raw in enumerate(source):
        line = raw.strip()
        if not line:
            if lines:
                lines.append("")
            continue
        if not rows and (re.fullmatch(r"[-=]{4,}|消息记录[（(].*|(?:消息记录|消息分组|消息对象)[:：].*|(?:以下是|以上是|微信好友|微信群聊|群聊).*聊天记录.*", line)
                         or line in ("Dear:", "Dear：")):
            continue
        stamp = sender = body = ""
        pipe = line.split("|", 2)
        start = FIRST.match(line)
        end = LAST.match(line) if not start else None
        following = source[index+1].strip() if index+1 < len(source) else ""
        # Some desktop clients put the nickname, timestamp and body on separate lines.
        separate_name = (
            not start and not end and not pending and len(line) <= 80
            and not re.search(r"[:：|，。！？]", line)
            and re.fullmatch(TOKEN, following) and ":" in following.replace("：", ":")
            and index + 2 < len(source) and not split_label(source[index+2].strip())
            and (not rows or lines)
        )
        # A header on its own normally consumes at least one body line. In
        # particular "明天下午 3:00 交报告" is not a sender and timestamp.
        needs_body = rows and not lines and rows[-1]["sender"]
        if needs_body and not (start and not line[start.end():].strip()) and not (
            len(pipe) == 3 and re.fullmatch(STAMP, pipe[0].strip())
        ):
            lines.append(raw)
            continue
        if len(pipe) == 3 and re.fullmatch(STAMP, pipe[0].strip()):
            stamp, sender, body = map(str.strip, pipe)
        elif separate_name:
            sender = line
        elif (
            end
            and not re.search(r"(?:明天|后天|今天|之前|请于|截止|上午|下午|晚上|中午|早上|周[一二三四五六日天])$", end[1])
            and not re.search(r"[:：]", end[1].rstrip(" :："))
            and not TOPIC.fullmatch(end[1].rstrip(" :："))
        ):
            sender, stamp, body = end.groups()
            sender = sender.rstrip(" :：")
        elif start:
            stamp = start["stamp"]
            rest = line[start.end():].strip()
            if not rest:
                day, clock = timestamp(stamp, today)
                if day:
                    shared = day
                pending = stamp if clock else ""
                if rows and not lines and rows[-1]["sender"] and not rows[-1]["time"]:
                    rows[-1].update(date=shared, time=clock, original=stamp)
                    pending = ""
                continue
            if rows and re.match(r"^(?:前|后|交|提交|截止|开始|上课|下课|开会|之前|到达|集合|请)", rest) and not split_label(rest):
                lines.append(raw)
                continue
            if label := split_label(rest):
                sender, body = label
            elif "\t" in rest:
                sender, body = rest.split("\t", 1)
            else:
                sender = rest.rstrip("：:")
        elif label := split_label(line):
            sender, body = label
        elif pending and following and not split_label(following) and not FIRST.match(following) and not LAST.match(following) and len(line) <= 64:
            sender = line
        elif pending or not rows:
            body = line
        else:
            lines.append(raw)
            continue
        finish()
        if len(rows) >= MAX_ROWS:
            invalid("预览最多一万条，请分批导入")
        row = record(sender, body or "", stamp or pending, today, shared)
        pending = ""
        if row["date"]:
            shared = row["date"]
        rows.append(row)
        if body:
            lines.append(body)
    finish()
    if pending:
        invalid("末尾时间后缺少消息，请核对原文")
    return rows


FIELDS = (
    ("发送人", "发言人", "用户名", "昵称", "姓名", "发送者", "sender", "name", "username", "from"),
    ("正文", "消息", "内容", "消息内容", "信息", "body", "text", "content", "message"),
    ("时间", "发送时间", "日期时间", "time", "timestamp", "sent_at", "datetime"),
    ("日期", "date"),
)


def cell(value):
    if value is None:
        return ""
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, (str, int, float)):
        return str(value).strip()
    invalid("表格字段应为文本或数字")


def structured(items, today):
    rows = []
    for i, item in enumerate(items, 1):
        if i > MAX_ROWS:
            invalid("预览最多一万条，请分批导入")
        if not isinstance(item, dict):
            invalid(f"第{i}条应为消息对象")
        obj = {cell(k).lower(): v for k, v in item.items()}
        sender, body, stamp, day = [
            next((cell(obj[k]) for k in keys if k in obj), "") for keys in FIELDS
        ]
        if not body:
            invalid(f"第{i}条缺少正文，请检查表头或字段名")
        rows.append(record(sender, body, (day + " " + stamp).strip(), today))
    return rows


def table(data):
    header = next(data, None)
    if not header or len(set(header)) != len(header):
        invalid("请检查表格首行列名，不能有重复列")
    for n, row in enumerate(data, 2):
        if not any(cell(v) for v in row):
            continue
        if len(row) != len(header):
            invalid(f"表格第{n}行列数不匹配")
        yield dict(zip(header, row))


def excel(data):
    from python_calamine import CalamineWorkbook
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(z.file_size for z in archive.infolist()) > 16 * 1024**2:
            invalid("工作簿解压后过大，请拆分")
    with CalamineWorkbook.from_filelike(io.BytesIO(data)) as book:
        if len(book.sheet_names) != 1:
            invalid("请将要导入的工作表单独另存为一个文件")
        sheet = book.get_sheet_by_index(0)
        if sheet.height > MAX_ROWS + 1 or sheet.width > 64 or sheet.height * sheet.width > 150000:
            invalid("工作表范围过大，请仅保留消息相关列并分批导入")
        yield from sheet.to_python()


def recognize(data, suffix, today=None):
    today = today or datetime.now(SHANGHAI).date()
    try:
        if suffix == "xlsx":
            rows = structured(table(excel(data)), today)
        else:
            if suffix not in ("txt", "csv", "json"):
                invalid("支持 TXT、CSV、JSON 和 XLSX 文件")
            text = data.decode("utf-8-sig")
            if suffix == "json":
                obj = json.loads(text)
                if isinstance(obj, dict):
                    obj = obj.get("messages", [obj])
                if not isinstance(obj, list):
                    invalid("JSON 应为消息数组")
                rows = structured(obj, today)
            elif suffix == "csv":
                rows = structured(table(csv.reader(io.StringIO(text), strict=True)), today)
            else:
                rows = pasted(text, today)
    except ContractError:
        raise
    except UnicodeDecodeError:
        invalid("请使用 UTF-8 编码")
    except Exception:
        invalid("文件损坏或格式不正确，请检查表头、文件类型和内容")
    if not rows:
        invalid("未找到聊天消息")
    return rows
