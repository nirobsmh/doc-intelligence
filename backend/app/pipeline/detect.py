"""Identify file type from magic bytes, not from the client-supplied extension or MIME type."""

from pathlib import Path

from app.pipeline.types import UnsupportedFileError

ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".xlsx", ".xls", ".csv"}

MIME = {
    "pdf": "application/pdf",
    "image": "image/*",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel",
    "csv": "text/csv",
}


def detect_file_type(filename: str, head: bytes) -> str:
    """Return one of: pdf, image, xlsx, xls, csv. Raises UnsupportedFileError."""
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise UnsupportedFileError(f"Extension {ext or '(none)'} is not allowed")

    if head.startswith(b"%PDF"):
        kind = "pdf"
    elif head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"\xff\xd8\xff"):
        kind = "image"
    elif head.startswith(b"II*\x00") or head.startswith(b"MM\x00*"):
        kind = "image"
    elif head.startswith(b"PK\x03\x04"):
        kind = "xlsx"
    elif head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        kind = "xls"
    elif ext == ".csv" and _looks_like_text(head):
        kind = "csv"
    else:
        raise UnsupportedFileError("File content does not match any supported type (possibly corrupted)")

    expected = {
        ".pdf": "pdf", ".jpg": "image", ".jpeg": "image", ".png": "image", ".tif": "image",
        ".tiff": "image", ".xlsx": "xlsx", ".xls": "xls", ".csv": "csv",
    }[ext]
    if kind != expected:
        raise UnsupportedFileError(f"File extension {ext} does not match its content ({kind})")
    return kind


def _looks_like_text(head: bytes) -> bool:
    if b"\x00" in head:
        return False
    for enc in ("utf-8", "latin-1"):
        try:
            head.decode(enc)
            return True
        except UnicodeDecodeError:
            continue
    return False
