"""Offline contract checks. Requires Python 3.11+ and jsonschema 4."""
import json
from pathlib import Path
from typing import get_type_hints
from jsonschema import Draft202012Validator, FormatChecker

root = Path(__file__).resolve().parent
def load(name):
    return json.loads((root / name).read_text(encoding="utf8"))

spec = load("openapi.json")
data = load("examples.json")
models = data["models"]
schemas = spec["components"]["schemas"]
types = {}
exec(compile((root / "modules.pyi").read_text(encoding="utf8"), "modules.pyi", "exec"), types)
def check(schema, value):
    wrapped = {"components": spec["components"], "allOf": [schema]}
    Draft202012Validator.check_schema(wrapped)
    Draft202012Validator(wrapped, format_checker=FormatChecker()).validate(value)

assert models.keys() == schemas.keys()
for name, schema in schemas.items():
    check(schema, models[name])
    for sample in schema["examples"]:
        check(schema, sample)
    if name in types and "properties" in schema:
        assert set(get_type_hints(types[name])) == set(schema["properties"]), name

ops = set()
for path, methods in spec["paths"].items():
    for method, op in methods.items():
        assert op["operationId"] not in ops
        ops.add(op["operationId"])
        for param in op["parameters"]:
            if param["in"] == "path":
                assert "{" + param["name"] + "}" in path
        for part in [op.get("requestBody", {}), *op["responses"].values()]:
            for media, body in part.get("content", {}).items():
                if media == "multipart/form-data":
                    assert set(body["schema"]["required"]) == {"file", "kb_id"}
                else:
                    check(body["schema"], body["example"])

for key, stream in data["streams"].items():
    names = []
    for item in stream.strip().split("\n\n"):
        event, payload = item.splitlines()
        name = event.removeprefix("event: ")
        check(spec["x-sse-events"][name], json.loads(payload.removeprefix("data: ")))
        names.append(name)
    assert names == (["delta", "sources", "done"] if key == "success" else ["error"])

for case, schema in dict(empty="Sources", offline="Sources", duplicate="Error", broken="Document").items():
    check(schemas[schema], data["cases"][case])
assert models["Message"]["sources"] == models["Sources"]["sources"]
assert models["Message"]["content"] == models["Delta"]["text"]
assert models["Done"]["message_id"] == models["Message"]["message_id"]
assert models["LocalSource"]["chunk_id"] == models["Hit"]["chunk"]["chunk_id"]
print(f"OK: {len(ops)} operations, {len(schemas)} models, 2 streams, 4 edge cases")
