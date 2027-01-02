"""Safe pure-stdlib DOCX resume text extractor with strict zip-bomb and XML guards."""

from __future__ import annotations

import io
import re
import zipfile
from xml.etree import ElementTree as ET

MAX_DOCX_BYTES = 5 * 1024 * 1024  # 5 MB compressed upload limit
MAX_DECOMPRESSED_BYTES = 15 * 1024 * 1024  # 15 MB total uncompressed safety ceiling
MAX_MEMBER_COUNT = 200
_WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def is_valid_docx_bytes(content: bytes) -> bool:
    """Return True if bytes look like a valid OOXML ZIP package containing word/document.xml."""
    if not content or len(content) > MAX_DOCX_BYTES or not content.startswith(b"PK\x03\x04"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_MEMBER_COUNT:
                return False
            total_uncompressed = sum(info.file_size for info in infos)
            if total_uncompressed > MAX_DECOMPRESSED_BYTES:
                return False
            return any(info.filename == "word/document.xml" for info in infos)
    except (zipfile.BadZipFile, OSError, ValueError):
        return False


def extract_text_from_docx(content: bytes) -> str:
    """Safely extract readable plain text from a DOCX file without external dependencies.

    Raises ValueError on oversized uploads, zip-bomb archives, or malformed DOCX payloads.
    """
    if not content:
        raise ValueError("Uploaded DOCX file is empty.")
    if len(content) > MAX_DOCX_BYTES:
        raise ValueError("DOCX file exceeds the 5MB size limit.")
    if not content.startswith(b"PK\x03\x04"):
        raise ValueError("The uploaded file is not a valid DOCX archive.")

    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_MEMBER_COUNT:
                raise ValueError("DOCX archive contains too many entries.")
            total_uncompressed = sum(info.file_size for info in infos)
            if total_uncompressed > MAX_DECOMPRESSED_BYTES:
                raise ValueError("DOCX archive exceeds safe decompressed size limit.")
            if "word/document.xml" not in zf.namelist():
                raise ValueError("DOCX file is missing word/document.xml.")

            with zf.open("word/document.xml") as doc_stream:
                xml_bytes = doc_stream.read(MAX_DECOMPRESSED_BYTES + 1)
            if len(xml_bytes) > MAX_DECOMPRESSED_BYTES:
                raise ValueError("DOCX document XML exceeds safe size limit.")
    except zipfile.BadZipFile as exc:
        raise ValueError("The uploaded DOCX file is corrupted.") from exc

    # Reject XML DOCTYPE / entity declarations defensively across the entire XML payload
    upper_xml = xml_bytes.upper()
    if b"<!DOCTYPE" in upper_xml or b"<!ENTITY" in upper_xml:
        raise ValueError("Unsafe XML declarations detected inside DOCX.")

    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise ValueError("Could not parse DOCX document XML.") from exc

    paragraphs: list[str] = []
    for para in root.iter(f"{_WORD_NS}p"):
        parts: list[str] = []
        for elem in para.iter():
            if elem.tag == f"{_WORD_NS}t" and elem.text:
                parts.append(elem.text)
            elif elem.tag == f"{_WORD_NS}tab":
                parts.append("\t")
            elif elem.tag in (f"{_WORD_NS}br", f"{_WORD_NS}cr"):
                parts.append("\n")
        line = "".join(parts).strip()
        if line:
            paragraphs.append(line)

    text = "\n".join(paragraphs)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        raise ValueError("No readable text found inside the uploaded DOCX file.")
    return text[:100_000]
