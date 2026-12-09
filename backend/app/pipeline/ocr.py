"""OCR with image preprocessing for poor-quality scans.

Strategy: run Tesseract on a cleaned image (grayscale -> upscale -> denoise -> deskew -> binarize -> remove table rules).
If confidence is still low, also try the plain grayscale image and keep whichever scores higher.
"""

import io
from dataclasses import dataclass

import cv2
import numpy as np
import pytesseract
from PIL import Image, ImageSequence, UnidentifiedImageError

from app.config import get_settings
from app.pipeline.types import CorruptFileError, PageText, ProgressFn, noop_progress


@dataclass
class OcrResult:
    text: str
    confidence: float  # mean word confidence 0..100


def _to_gray(img: Image.Image) -> np.ndarray:
    arr = np.array(img.convert("RGB"))
    return cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)


def _deskew(gray: np.ndarray) -> np.ndarray:
    inv = cv2.bitwise_not(gray)
    _, thresh = cv2.threshold(inv, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    coords = np.column_stack(np.where(thresh > 0))
    if len(coords) < 50:
        return gray
    angle = cv2.minAreaRect(coords)[-1]
    # OpenCV returns angles in [0, 90); map to a small correction around 0.
    if angle > 45:
        angle -= 90
    if abs(angle) < 0.3 or abs(angle) > 15:
        return gray
    h, w = gray.shape
    m = cv2.getRotationMatrix2D((w // 2, h // 2), angle, 1.0)
    return cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def _remove_rules(binary: np.ndarray) -> np.ndarray:
    """Paint long horizontal lines (table rules) white: Tesseract often drops a text row that touches one."""
    inv = cv2.bitwise_not(binary)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(40, binary.shape[1] // 25), 1))
    rules = cv2.morphologyEx(inv, cv2.MORPH_OPEN, kernel)
    rules = cv2.dilate(rules, np.ones((3, 1), np.uint8))
    return cv2.bitwise_or(binary, rules)


def preprocess(gray: np.ndarray) -> np.ndarray:
    h, w = gray.shape
    if max(h, w) < 1800:  # small/low-dpi images: upscale so glyphs are ~30px tall
        scale = 1800 / max(h, w)
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    gray = cv2.medianBlur(gray, 3)
    gray = _deskew(gray)
    binary = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15)
    return _remove_rules(binary)


def _tesseract(img: np.ndarray, lang: str) -> OcrResult:
    data = pytesseract.image_to_data(img, lang=lang, config="--psm 6", output_type=pytesseract.Output.DICT)
    lines: dict[tuple[int, int, int], list[str]] = {}
    confs: list[float] = []
    for i, word in enumerate(data["text"]):
        if not word.strip():
            continue
        conf = float(data["conf"][i])
        if conf >= 0:
            confs.append(conf)
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(word)
    text = "\n".join(" ".join(ws) for _, ws in sorted(lines.items()))
    return OcrResult(text=text, confidence=float(np.mean(confs)) if confs else 0.0)


def ocr_image(img: Image.Image) -> OcrResult:
    settings = get_settings()
    gray = _to_gray(img)
    best = _tesseract(preprocess(gray), settings.ocr_lang)
    if best.confidence < settings.ocr_min_confidence:
        alt = _tesseract(gray, settings.ocr_lang)
        if alt.confidence > best.confidence:
            best = alt
    return best


def _png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def ingest_image(data: bytes, progress: ProgressFn = noop_progress) -> list[PageText]:
    """OCR a JPG/PNG/TIFF. Multi-frame TIFFs become multiple pages."""
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError) as e:
        raise CorruptFileError(f"Cannot decode image: {e}") from e

    frames = [f.copy() for f in ImageSequence.Iterator(img)]
    settings = get_settings()
    pages: list[PageText] = []
    for i, frame in enumerate(frames, start=1):
        res = ocr_image(frame)
        low = res.confidence < settings.ocr_min_confidence
        pages.append(
            PageText(
                page_number=i,
                text=res.text,
                method="ocr",
                ocr_confidence=round(res.confidence, 1),
                image_png=_png_bytes(frame) if low else None,
            )
        )
        progress(i / len(frames))
    return pages
