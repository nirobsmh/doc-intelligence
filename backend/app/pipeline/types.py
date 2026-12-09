from collections.abc import Callable
from dataclasses import dataclass, field


class CorruptFileError(Exception):
    """The file cannot be opened or parsed as its declared type."""


class UnsupportedFileError(Exception):
    """The file type is not accepted."""


@dataclass
class PageText:
    page_number: int  # 1-based (sheet index for spreadsheets)
    text: str
    method: str  # pdf_text | ocr | sheet | csv
    ocr_confidence: float | None = None
    label: str | None = None  # sheet name
    image_png: bytes | None = None  # kept only for low-confidence OCR pages (vision fallback)


@dataclass
class StructuredRecord:
    """An invoice read directly from a spreadsheet row group (no LLM needed)."""

    source_ref: str
    page_number: int
    fields: dict  # canonical field -> raw value
    line_items: list[dict] = field(default_factory=list)


@dataclass
class IngestResult:
    pages: list[PageText]
    records: list[StructuredRecord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def page_count(self) -> int:
        return len(self.pages)

    @property
    def full_text(self) -> str:
        return "\n\n".join(
            f"--- {'Sheet ' + p.label if p.label else 'Page ' + str(p.page_number)} ---\n{p.text}" for p in self.pages
        )


ProgressFn = Callable[[float], None]


def noop_progress(_: float) -> None:
    pass
