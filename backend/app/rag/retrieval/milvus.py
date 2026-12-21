"""专用集合只保存标识与向量。所有查询限定归属。"""

import json
from threading import Lock
from uuid import UUID

DIMENSION = 2048
FIELDS = ("chunk_id", "user_id", "kb_id", "doc_id")


def literal(value):
    return json.dumps(str(UUID(value)))


def owner(scope):
    return (
        f"user_id == {literal(scope['user_id'])} and kb_id == {literal(scope['kb_id'])}"
    )


class MilvusIndex:
    def __init__(self, client, collection="msks_chunks_v1"):
        self.client = client
        self.name = collection
        self.lock = Lock()
        self.loaded = False

    def ensure(self):
        with self.lock:
            if self.loaded:
                return
            from pymilvus import DataType, MilvusClient

            c = self.client
            if not c.has_collection(self.name, timeout=10):
                schema = MilvusClient.create_schema(
                    auto_id=False, enable_dynamic_field=False
                )
                for field in FIELDS:
                    schema.add_field(
                        field,
                        DataType.VARCHAR,
                        max_length=36,
                        is_primary=field == "chunk_id",
                    )
                schema.add_field("vector", DataType.FLOAT_VECTOR, dim=DIMENSION)
                params = c.prepare_index_params()
                params.add_index("vector", index_type="FLAT", metric_type="L2")
                c.create_collection(
                    self.name, schema=schema, index_params=params, timeout=30
                )
            desc = c.describe_collection(self.name, timeout=10)
            fields = {f["name"]: f for f in desc["fields"]}
            if (
                set(fields) != set(FIELDS) | {"vector"}
                or not fields["chunk_id"].get("is_primary")
                or int(fields["vector"]["params"]["dim"]) != DIMENSION
                or any(fields[k]["type"] != DataType.VARCHAR for k in FIELDS)
            ):
                raise ValueError("Milvus schema mismatch")
            c.load_collection(self.name, timeout=30)
            self.loaded = True

    def upsert(self, rows):
        self.ensure()
        total = 0
        for start in range(0, len(rows), 128):
            batch = rows[start : start + 128]
            existing = self.client.get(
                self.name,
                ids=[r["chunk_id"] for r in batch],
                output_fields=list(FIELDS),
                consistency_level="Strong",
                timeout=15,
            )
            if any(any(r[k] != batch[0][k] for k in FIELDS[1:]) for r in existing):
                raise ValueError("chunk_id belongs to another document")
            result = self.client.upsert(self.name, data=batch, timeout=30)
            total += int(result["upsert_count"])
        return total

    def delete(self, key):
        condition = owner(key) + " and doc_id == " + literal(key["doc_id"])
        if not self.client.has_collection(self.name, timeout=10):
            return
        self.ensure()
        self.client.delete(self.name, filter=condition, timeout=30)

    def search(self, scope, documents, vector):
        if not documents:
            return []
        condition = (
            owner(scope)
            + " and doc_id in ["
            + ",".join(literal(d) for d in sorted(documents))
            + "]"
        )
        self.ensure()
        result = self.client.search(
            self.name,
            data=[vector],
            filter=condition,
            limit=10,
            search_params={"metric_type": "L2", "params": {}},
            consistency_level="Strong",
            output_fields=["doc_id"],
            timeout=15,
        )
        return [
            (
                row["chunk_id"] if "chunk_id" in row else row["id"],
                row["entity"]["doc_id"],
            )
            for row in result[0]
        ]
