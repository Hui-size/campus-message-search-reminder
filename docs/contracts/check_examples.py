"""Offline contract checks. Requires Python 3.11+ and jsonschema 4."""

import ast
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
assert spec["info"]["version"] == "2.0.0"
runtime = root.parents[1] / "backend/app/contracts/__init__.py"


def signature(path):
    tree = ast.parse(path.read_text(encoding="utf8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node.body = []
    return ast.dump(tree)


assert signature(runtime) == signature(root / "modules.pyi"), (
    "Python module handoff is stale"
)
types = {}
exec(
    compile((root / "modules.pyi").read_text(encoding="utf8"), "modules.pyi", "exec"),
    types,
)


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
        assert types[name].__required_keys__ == set(schema["required"]), name

for key, submodel in schemas["Source"]["discriminator"]["mapping"].items():
    assert schemas[submodel.rsplit("/", 1)[-1]]["properties"]["type"]["enum"] == [key]
assert set(schemas["Source"]["discriminator"]["mapping"].values()) == {
    v["$ref"] for v in schemas["Source"]["oneOf"]
}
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
                    expected = (
                        {"kb_id", "source_id"}
                        if path == "/api/chat-imports"
                        else {"file", "kb_id"}
                    )
                    assert set(body["schema"]["required"]) == expected
                else:
                    check(body["schema"], body["example"])

for key, stream in data["streams"].items():
    names = []
    for item in stream.strip().split("\n\n"):
        event, payload = item.splitlines()
        name = event.removeprefix("event: ")
        check(spec["x-sse-events"][name], json.loads(payload.removeprefix("data: ")))
        names.append(name)
    assert names == (
        ["delta", "sources", "done"] if key in ("success", "chat") else ["error"]
    )

for case, schema in dict(
    empty="Sources", offline="Sources", duplicate="Error", broken="Document"
).items():
    check(schemas[schema], data["cases"][case])
assert models["Message"]["sources"] == models["Sources"]["sources"]
assert models["Message"]["content"] == models["Delta"]["text"]
assert models["Done"]["message_id"] == models["Message"]["message_id"]
assert models["LocalSource"]["chunk_id"] == models["Hit"]["chunk"]["chunk_id"]
print(
    f"OK: {len(ops)} operations, {len(schemas)} models, {len(data['streams'])} streams, 4 edge cases"
)
