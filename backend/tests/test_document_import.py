"""合成 UTF-8 Markdown、OOXML 和 PDF；不读取用户文档。"""

from io import BytesIO
from zipfile import ZipFile

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.engines.rag.importer import MAX_BINARY, MAX_TEXT


def docx(paragraph, *, macro=False):
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        document = f"""<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>
        <w:p><w:r><w:t>{paragraph}</w:t></w:r></w:p>
        <w:tbl><w:tr><w:tc><w:p><w:r><w:t>白鹭观测台</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>北门开放</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
        </w:body></w:document>"""
        archive.writestr("word/document.xml", document)
        if macro:
            archive.writestr("word/vbaProject.bin", b"unsupported")
    return stream.getvalue()


def pdf(*texts, encrypted=False):
    writer = PdfWriter()
    for text in texts:
        page = writer.add_blank_page(width=120, height=120)
        if text:
            font = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                }
            )
            page[NameObject("/Resources")] = DictionaryObject(
                {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
            )
            content = DecodedStreamObject()
            content.set_data(f"BT /F1 12 Tf 10 50 Td ({text}) Tj ET".encode())
            page[NameObject("/Contents")] = content
    if encrypted:
        writer.encrypt("test-pass")
    stream = BytesIO()
    writer.write(stream)
    return stream.getvalue()


def upload(api, name, blob, user="admin"):
    return api.client.post(
        "/api/documents", files={"file": (name, blob)}, data={"source": "离线样例"}, headers=api.tokens[user]
    )


def test_word_tables_retrieve_and_update(api):
    first = upload(api, "观鸟指南.DOCX", docx("从东码头出发。"))
    assert first.status_code == 200, first.text
    info = api.get(f"documents/{first.json()['document_id']}", "admin")
    assert "Word 第 1 段" in info["body"] and "东码头" in info["body"]
    refs = api.post("rag/ask", {"question": "白鹭观测台"})["citations"]
    assert any("Word 表 1 第 1 行" in c["heading_path"] and "北门开放" in c["snippet"] for c in refs)
    assert upload(api, "观鸟指南.docx", docx("从东码头出发。")).status_code == 400
    assert upload(api, "观鸟指南.md", "# 新版\n西码头出发".encode()).json()["version"] == 2
    versions = api.get("documents", "admin", keyword="观鸟指南")["items"]
    assert [(v["version"], v["active"]) for v in versions] == [(2, True), (1, False)]


def test_pdf_page_reference(api):
    result = upload(api, "guide.pdf", pdf("First chapter", "MoonlitBay"))
    assert result.status_code == 200, result.text
    refs = api.post("rag/ask", {"question": "MoonlitBay"})["citations"]
    assert refs[0]["heading_path"] == "PDF 第 2 页"
    assert refs[0]["line"] == 4 and refs[0]["snippet"] == "MoonlitBay"


@pytest.mark.parametrize(
    "filename,sample,status,reason",
    [
        ("scan.pdf", pdf(""), 400, "OCR"),
        ("protected.pdf", pdf("demo", encrypted=True), 400, "加密"),
        ("broken.pdf", b"%PDF-1.7 abc", 400, "PDF"),
        ("wrong.docx", b"not a document", 400, "docx"),
        ("macro.docx", docx("sample", macro=True), 400, "宏"),
        ("legacy.doc", b"content", 400, "docx"),
        ("over.md", b"x" * (MAX_TEXT + 1), 413, "256 KB"),
        ("invalid.md", b"\xff\xfe", 400, "UTF-8"),
        ("empty.md", b"", 400, "空"),
        ("over.pdf", pdf(*[""] * 101), 413, "100"),
    ],
)
def test_rejection_keeps_index(api, filename, sample, status, reason):
    before = api.get("documents", "admin")["index"]
    r = upload(api, filename, sample)
    assert r.status_code == status and reason in r.json()["detail"], r.text
    assert api.get("documents", "admin")["index"] == before


def test_permissions_and_binary_limit(api):
    assert upload(api, "资料.pdf", b"bogus", "traveler").status_code == 403
    assert upload(api, "资料.docx", b"x" * (MAX_BINARY + 1)).status_code == 413
