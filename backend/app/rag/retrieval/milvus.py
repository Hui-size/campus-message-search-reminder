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

    def indexed_ids(self, key, ids):
        """Only resume immutable SQL chunks owned by this exact document."""
        self.ensure()
        found = set()
        for start in range(0, len(ids), 128):
            rows = self.client.get(
                self.name, ids=ids[start:start + 128], output_fields=list(FIELDS),
                consistency_level="Strong", timeout=15,
            )
            for row in rows:
                if any(row[k] != key[k] for k in FIELDS[1:]):
                    raise ValueError("chunk_id belongs to another document")
                found.add(row["chunk_id"])
        return found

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
        self._delete(condition)

    def delete_batches(self, scope, ids):
        if not ids:
            return
        selected = ", ".join(literal(doc_id) for doc_id in ids)
        self._delete(owner(scope) + f" and doc_id in [{selected}]")

    def delete_kb(self, scope):
        self._delete(owner(scope))

    def _delete(self, condition):
        if not self.client.has_collection(self.name, timeout=10):
            return
        self.ensure()
        self.client.delete(self.name, filter=condition, timeout=30)

    def search(self, scope, documents, vector, *, allowed=None):
        if not documents or (allowed is not None and not allowed):
            return []
        self.ensure()
        # Bound expression size. Every batch returns its own top 10 by L2 distance.
        ids = sorted(allowed if allowed is not None else documents)
        matches = []
        for start in range(0, len(ids), 256):
            batch = ids[start : start + 256]
            docs = (
                sorted({allowed[cid] for cid in batch})
                if allowed is not None
                else batch
            )
            if not set(docs).issubset(documents):
                raise ValueError("Invalid document scope")
            condition = (
                owner(scope) + " and doc_id in [" + ",".join(map(literal, docs)) + "]"
            )
            if allowed is not None:
                condition += " and chunk_id in [" + ",".join(map(literal, batch)) + "]"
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
            for row in result[0]:
                cid = row["chunk_id"] if "chunk_id" in row else row["id"]
                doc = row["entity"]["doc_id"]
                if doc in docs and (
                    allowed is None or (cid in batch and allowed[cid] == doc)
                ):
                    matches.append((float(row.get("distance", 0)), cid, doc))
        matches.sort(key=lambda item: item[0])
        return [(cid, doc) for _, cid, doc in matches[:10]]
