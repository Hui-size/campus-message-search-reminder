"""PDF / TXT / Markdown 附件解析与切分边界自测（卢梓铭 / feature/documents）。"""

from io import BytesIO

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.contracts import ContractError
from app.documents.parsers import pdf as pdf_parser
from app.documents.parsers.mock import parse
from app.documents.splitter import CHUNK_SIZE, split

KEY = {"user_id": "user-1", "kb_id": "kb-1", "doc_id": "doc-1"}


def add_text_page(writer: PdfWriter, text: str):
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
    )
    stream = DecodedStreamObject()
    stream.set_data(
        f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    )
    page[NameObject("/Contents")] = writer._add_object(stream)
    return page


def add_drawing_page(writer: PdfWriter):
    page = writer.add_blank_page(width=612, height=792)
    stream = DecodedStreamObject()
    stream.set_data(b"0.2 0.4 0.8 rg 72 600 200 120 re f")
    page[NameObject("/Contents")] = writer._add_object(stream)
    return page


def build_pdf(*pages: tuple[str, str | None], password: str | None = None) -> bytes:
    writer = PdfWriter()
    for kind, text in pages:
        if kind == "text":
            add_text_page(writer, text or "")
        elif kind == "draw":
            add_drawing_page(writer)
        else:
            writer.add_blank_page(width=612, height=792)
    if password is not None:
        writer.encrypt(user_password=password, owner_password="owner-secret")
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_pdf_text_and_real_page_numbers():
    data = build_pdf(("text", "Page one hello"), ("text", "Page two world"))
    assert parse("notes.pdf", data) == [
        {"page": 1, "text": "Page one hello"},
        {"page": 2, "text": "Page two world"},
    ]


def test_blank_middle_page_is_skipped_without_renumbering():
    data = build_pdf(
        ("text", "Page one"),
        ("blank", None),
        ("text", "Page three"),
    )
    assert parse("notes.pdf", data) == [
        {"page": 1, "text": "Page one"},
        {"page": 3, "text": "Page three"},
    ]


@pytest.mark.parametrize("pages", [("blank", None), ("draw", None)])
def test_pdf_without_text_layer_reports_no_text(pages):
    data = build_pdf(pages)
    with pytest.raises(ContractError) as exc:
        parse("scan.pdf", data)
    assert exc.value.code == "NO_TEXT"


def test_pdf_without_pages_reports_no_text():
    with pytest.raises(ContractError) as exc:
        parse("empty.pdf", build_pdf())
    assert exc.value.code == "NO_TEXT"


def test_empty_pdf_bytes_report_empty_file():
    with pytest.raises(ContractError) as exc:
        parse("empty.pdf", b"")
    assert exc.value.code == "EMPTY_FILE"


def test_non_pdf_bytes_with_pdf_extension_report_parse_failed():
    with pytest.raises(ContractError) as exc:
        parse("fake.pdf", b"this is not a pdf")
    assert exc.value.code == "PARSE_FAILED"
    assert "文件头" in exc.value.message


def test_truncated_pdf_reports_parse_failed():
    with pytest.raises(ContractError) as exc:
        parse("broken.pdf", b"%PDF-1.4\nnot a real document")
    assert exc.value.code == "PARSE_FAILED"


def test_password_protected_pdf_reports_parse_failed():
    data = build_pdf(("text", "Secret"), password="open-secret")
    with pytest.raises(ContractError) as exc:
        parse("secret.pdf", data)
    assert exc.value.code == "PARSE_FAILED"
    assert "加密" in exc.value.message


def test_owner_password_only_pdf_still_reads_text():
    data = build_pdf(("text", "Readable secret"), password="")
    assert parse("owner.pdf", data) == [
        {"page": 1, "text": "Readable secret"}
    ]


def test_too_many_pages_rejected(monkeypatch):
    monkeypatch.setattr(pdf_parser, "MAX_PAGES", 1)
    data = build_pdf(("text", "One"), ("text", "Two"))
    with pytest.raises(ContractError) as exc:
        parse("long.pdf", data)
    assert exc.value.code == "PARSE_FAILED"
    assert "页数" in exc.value.message


def test_utf8_bom_text_is_preserved():
    assert parse("notice.txt", b"\xef\xbb\xbfRoom 307\n") == [
        {"page": None, "text": "Room 307"}
    ]


def test_markdown_keeps_body_without_page_number():
    data = "# 通知\n\n- 截止：28 日".encode("utf8")
    assert parse("notice.md", data) == [
        {"page": None, "text": "# 通知\n\n- 截止：28 日"}
    ]


@pytest.mark.parametrize("name", ["notes.txt", "notes.md"])
def test_invalid_utf8_text_reports_parse_failed(name):
    with pytest.raises(ContractError) as exc:
        parse(name, b"bad \xff bytes")
    assert exc.value.code == "PARSE_FAILED"
    assert "UTF-8" in exc.value.message


@pytest.mark.parametrize("data", [b"", b"  \n\t"])
def test_blank_text_reports_no_text(data):
    with pytest.raises(ContractError) as exc:
        parse("blank.txt", data)
    assert exc.value.code == "NO_TEXT"


def test_splitter_501_chars_has_no_overlap_and_keeps_page():
    text = "x" * 501
    chunks = split(KEY, "a.txt", [{"page": 7, "text": text}])
    assert [chunk["text"] for chunk in chunks] == ["x" * CHUNK_SIZE, "x"]
    assert "".join(chunk["text"] for chunk in chunks) == text
    assert [chunk["chunk_index"] for chunk in chunks] == [0, 1]
    assert all(chunk["page"] == 7 for chunk in chunks)
    assert all(len(chunk["text"]) <= CHUNK_SIZE for chunk in chunks)


def test_splitter_continues_indexes_across_pages():
    chunks = split(
        KEY,
        "a.txt",
        [
            {"page": 1, "text": "a" * 501},
            {"page": 2, "text": "b"},
        ],
    )
    assert [chunk["chunk_index"] for chunk in chunks] == [0, 1, 2]
    assert [chunk["page"] for chunk in chunks] == [1, 1, 2]


def test_splitter_skips_pages_without_text():
    chunks = split(
        KEY,
        "a.txt",
        [
            {"page": 1, "text": "   "},
            {"page": 2, "text": "ok"},
        ],
    )
    assert len(chunks) == 1
    assert chunks[0]["page"] == 2
    assert chunks[0]["text"] == "ok"


def test_uploaded_pdf_flows_through_document_service_with_pages():
    from app.core.config import uid
    from app.services.workspace import Workspace

    data = build_pdf(
        ("text", "First"),
        ("blank", None),
        ("text", "Third"),
    )
    workspace = Workspace("pdf-reader")
    kb, doc = uid(), uid()
    workspace.repo.kbs[kb] = {}
    key = dict(workspace.repo.scope(kb), doc_id=doc)
    saved = workspace.documents.save_upload(key, "report.pdf", BytesIO(data))
    workspace.repo.docs[doc] = dict(
        key, filename=saved["filename"], status="pending"
    )
    workspace.process(key)
    assert workspace.repo.docs[doc]["status"] == "ready"
    assert workspace.documents.read_document(key) == [
        {"page": 1, "text": "First"},
        {"page": 3, "text": "Third"},
    ]
    chunks = workspace.repo.ready_chunks(workspace.repo.scope(kb))
    assert [chunk["page"] for chunk in chunks] == [1, 3]


def test_blank_pdf_marks_document_failed_without_indexing():
    from app.core.config import uid
    from app.services.workspace import Workspace

    data = build_pdf(("blank", None))
    workspace = Workspace("pdf-reader")
    kb, doc = uid(), uid()
    workspace.repo.kbs[kb] = {}
    key = dict(workspace.repo.scope(kb), doc_id=doc)
    saved = workspace.documents.save_upload(key, "blank.pdf", BytesIO(data))
    workspace.repo.docs[doc] = dict(
        key, filename=saved["filename"], status="pending"
    )
    workspace.process(key)
    failed = workspace.repo.docs[doc]
    assert failed["status"] == "failed"
    assert failed["error_code"] == "NO_TEXT"
    assert workspace.repo.ready_chunks(workspace.repo.scope(kb)) == []
