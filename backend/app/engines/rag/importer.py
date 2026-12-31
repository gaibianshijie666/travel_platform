"""仅从上传字节提取正文，不保存文件、不加载远程关系或执行附件。"""

import re
from io import BytesIO
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring
from fastapi import HTTPException
from pypdf import PdfReader

from app.core.common import BusinessError
from app.engines.rag.ingest import chunks

MAX_TEXT = 256 * 1024
MAX_BINARY = 8 * 1024 * 1024
LIMITS = {".md": MAX_TEXT, ".docx": MAX_BINARY, ".pdf": MAX_BINARY}
MAX_PAGES = 100
MAX_PARTS = 512


def _plain(text: str) -> str:
    # 外部文档的井号不应覆盖 PDF 页码、Word 段落编号等定位标题。
    return re.sub(r"(?m)^(\s*)#(?=\s|#)", r"\1＃", text.strip())


def _pdf(raw: bytes):
    if not raw.startswith(b"%PDF-") or b"%%EOF" not in raw[-2048:]:
        raise BusinessError("PDF 格式无效或文件不完整，请重新导出。")
    with PdfReader(BytesIO(raw)) as reader:
        if reader.is_encrypted:
            raise BusinessError("不支持加密 PDF，请先导出未加密的文件。")
        if len(reader.pages) > MAX_PAGES:
            raise HTTPException(413, "单份 PDF 最多 100 页，请拆分上传。")
        for i, page in enumerate(reader.pages, 1):
            text = page.extract_text().strip()
            if text and text.count("\ufffd") <= len(text) * 0.1:
                yield f"PDF 第 {i} 页", text
            elif text or page.get("/Contents"):
                raise BusinessError(f"PDF 第 {i} 页没有可识别文字。扫描件请先做 OCR，或删除空白页。")


def _docx(raw: bytes):
    with ZipFile(BytesIO(raw)) as doc:
        if len(doc.filelist) > 1024 or sum(e.file_size for e in doc.filelist) > 32 * 1024 * 1024:
            raise HTTPException(413, "Word 文件解压后过大或附件过多，请拆分或移除图片。")
        names = doc.namelist()
        if any(e.flag_bits & 1 for e in doc.filelist):
            raise BusinessError("不支持加密的 Word 文件，请重新导出。")
        if (
            "[Content_Types].xml" not in names
            or names.count("word/document.xml") != 1
            or any(path.lower().endswith("vbaproject.bin") for path in names)
        ):
            raise BusinessError("请选择不含宏的 .docx 文档。")
        with doc.open("word/document.xml") as source:
            xml = source.read(4 * 1024 * 1024 + 1)
    if len(xml) > 4 * 1024 * 1024:
        raise HTTPException(413, "Word 正文结构过大，请分成多份文档。")
    body = fromstring(xml, forbid_dtd=True).find("{*}body")
    if body is None:
        raise BusinessError("找不到 Word 正文，请重新导出 .docx 文件。")

    def content(node):
        texts = []
        for part in node.iter():
            if part.tag.endswith("}t"):
                texts.append(part.text or "")
            elif part.tag.endswith(("}tab", "}br", "}cr")):
                texts.append(" ")
        return "".join(texts).strip()

    paragraph = table = 0
    for block in body:
        if block.tag.endswith("}p"):
            paragraph += 1
            if text := content(block):
                yield f"Word 第 {paragraph} 段", text
        elif block.tag.endswith("}tbl"):
            table += 1
            for i, row in enumerate(block.findall("{*}tr"), 1):
                cells = [
                    " / ".join(content(p) for p in cell.iterfind(".//{*}p")) for cell in row.findall("{*}tc")
                ]
                if any(cells):
                    yield f"Word 表 {table} 第 {i} 行", " | ".join(cells)


def extract(extension: str, raw: bytes) -> str:
    if extension not in LIMITS:
        raise BusinessError("请选择 Markdown（.md）、Word（.docx）或文字版 PDF。")
    if len(raw) > LIMITS[extension]:
        limit = "256 KB" if extension == ".md" else "8 MB"
        raise HTTPException(413, f"单份 {extension} 文件不能超过 {limit}，请拆分上传。")
    if not raw:
        raise BusinessError("文件为空，请重新选择。")
    if extension == ".md":
        try:
            body = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise BusinessError("Markdown 请使用 UTF-8 编码。") from exc
    else:
        parts = []
        total = 0
        try:
            for location, text in _pdf(raw) if extension == ".pdf" else _docx(raw):
                part = f"## {location}\n{_plain(text)}\n"
                total += len(part.encode("utf-8"))
                if total > MAX_TEXT or len(parts) >= MAX_PARTS:
                    raise HTTPException(413, "提取正文超过 256 KB 或 512 个片段，请拆分上传。")
                parts.append(part)
        except (HTTPException, BusinessError):
            raise
        except Exception as exc:
            raise BusinessError(f"{extension} 文件损坏、加密或格式不匹配，请重新导出。") from exc
        body = "".join(parts)
    if not body.strip() or "\x00" in body:
        raise BusinessError("未找到有效正文。图片或扫描件请先做 OCR，再上传带文字的文档。")
    if len(chunks(body)) > MAX_PARTS:
        raise HTTPException(413, "正文超过 512 个索引片段，请拆分上传。")
    return body
