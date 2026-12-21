import json
import os
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[3]
if os.getenv("APP_MODE", "mock") != "mock":
    raise RuntimeError("当前仅支持 mock 模式，尚未接入真实数据服务")
SPEC = json.loads((ROOT / "docs/contracts/openapi.json").read_text("utf8"))
SAMPLES = json.loads((ROOT / "docs/contracts/examples.json").read_text("utf8"))[
    "models"
]


def uid():
    return str(uuid4())


def now():
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )
