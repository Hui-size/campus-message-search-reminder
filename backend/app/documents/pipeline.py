from hashlib import sha256
from pathlib import Path
from typing import BinaryIO
from app.contracts import DocumentKey, Page, StoredFile
from app.db.memory import require
from .splitter import split
from .parsers.mock import parse


class DocumentService:
    def __init__(self, repo, rag):
        self.repo, self.rag = repo, rag

    def save_upload(
        self, key: DocumentKey, filename: str, file: BinaryIO
    ) -> StoredFile:
        require(
            Path(filename).suffix.lower() in (".md", ".pdf", ".txt"),
            "UNSUPPORTED_TYPE",
            "仅支持 PDF、MD、TXT",
        )
        limit = 20 * 1024 * 1024
        data = file.read(limit + 1)
        require(data, "EMPTY_FILE", "文件为空")
        require(len(data) <= limit, "FILE_TOO_LARGE", "文件超过 20 MiB")
        digest = sha256(data).hexdigest()
        require(
            not any(
                d["kb_id"] == key["kb_id"]
                and i in self.repo.files
                and self.repo.files[i]["sha256"] == digest
                for i, d in self.repo.docs.items()
            ),
            "DUPLICATE_DOCUMENT",
            "此库已有相同内容",
        )
        result = dict(
            filename=filename,
            storage_key=key["doc_id"],
            sha256=digest,
            size_bytes=len(data),
        )
        self.repo.files[key["doc_id"]] = dict(result, data=data)
        return result

    def ingest(self, key: DocumentKey) -> int:
        f = self.repo.files[self.repo.storage_key(key)]
        chunks = split(key, f["filename"], parse(f["filename"], f["data"]))
        self.repo.begin_index(key, chunks)
        return self.rag.index_documents(key, chunks)

    def read_document(self, key: DocumentKey) -> list[Page]:
        f = self.repo.files[self.repo.storage_key(key)]
        require(
            self.repo.docs[key["doc_id"]]["status"] == "ready",
            "DOC_NOT_READY",
            "文档不可用",
        )
        return parse(f["filename"], f["data"])

    def purge(self, key: DocumentKey) -> None:
        self.rag.delete_document(key)
        self.repo.files.pop(self.repo.storage_key(key), None)
        self.repo.chunks.pop(key["doc_id"], None)
