"""규정 PDF(데이터/*.pdf)를 MarkItDown으로 Markdown(corpus/*.md)으로 변환한다.

    pip install "markitdown[pdf]"
    python scripts/convert_docs.py

변환 뒤에 머리글·쪽 번호 같은 잔여물을 지우고, 조항 제목을 Markdown 제목으로 바꾼다.
rag.py는 이 제목을 기준으로 문서를 조항 단위로 나눈다.

행동강령은 2단 편집이라 MarkItDown 기본 변환기를 쓰면 본문을 표로 잘못 인식해 좌우 단의
문장이 섞인다. 그래서 단을 나눠 읽는 전용 변환기(ConductPdfConverter)를 MarkItDown에 등록해 쓴다.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import pdfplumber
from markitdown import DocumentConverter, DocumentConverterResult, MarkItDown

ROOT = Path(__file__).resolve().parent.parent
PDF_DIR = ROOT / "데이터"
OUT_DIR = ROOT / "corpus"


# ------------------------------------------------------------ 행동강령 ---

# 항목별 인쇄 쪽 시작/끝 (PDF 쪽 = 인쇄 쪽 + 2)
CONDUCT_ITEMS = [
    ("들어가기에 앞서", 8, 9),
    ("신뢰할 수 있는 마케팅", 12, 14), ("제품 안전", 15, 17), ("제품규격", 18, 20),
    ("고객의 개인정보 보호", 21, 23),
    ("공평한 인사관리", 26, 28), ("상호 존중의 조직문화", 29, 31), ("건강하고 안전한 근무환경", 32, 35),
    ("경쟁 정보의 수집", 38, 40), ("제3자 정보의 올바른 사용", 41, 42), ("공정거래", 43, 44),
    ("경쟁사와의 관계", 45, 47), ("협력업체와의 관계", 48, 50), ("올바른 커뮤니케이션", 51, 53),
    ("타인 지적재산권의 존중", 54, 55), ("뇌물수수 금지", 56, 59),
    ("환경보호", 62, 64), ("국제거래질서의 존중", 65, 67),
    ("정보보안과 기밀 유지", 70, 72), ("회사 지적재산의 보호", 73, 75),
    ("정보통신수단 이용시 유의사항", 76, 78), ("기록 관리 및 보존", 79, 81),
    ("내부자 정보", 82, 84), ("공시", 85, 87),
]
SUBHEADS = {"사례", "우리의 원칙", "기본지식", "정도의 실천", "유의사항", "바람직한 대처방식"}
BODY_TOP, BODY_BOTTOM = 45, 795  # 위쪽 메뉴와 아래쪽 꼬리말을 뺀 본문 영역(pt)
COLUMN_GAP = 190  # 글머리표 사이가 이보다 벌어져 있으면 2단


def _band_text(page, top: float, bottom: float) -> str:
    """세로 구간 하나의 글을 읽는다. 2단이면 왼쪽 단을 다 읽고 오른쪽 단을 읽는다."""
    band = page.within_bbox((0, top, page.width, bottom))
    words = band.extract_words()
    bullets = [w["x0"] for w in words if w["text"].startswith("•")]
    if not bullets or max(bullets) - min(bullets) < COLUMN_GAP:
        return band.extract_text()
    split = min(x for x in bullets if x - min(bullets) >= COLUMN_GAP) - 4
    crossing = [w for w in words if w["x0"] < split - 1 and w["x1"] > split + 1]
    if crossing:  # 단 위에 가로로 놓인 제목
        title_bottom = max(w["bottom"] for w in crossing)
        if title_bottom > min(w["top"] for w in words) + 80:
            raise ValueError(f"{page.page_number}쪽: 단 경계를 넘는 글 {[w['text'] for w in crossing]}")
        return (page.within_bbox((0, top, page.width, title_bottom)).extract_text() + "\n"
                + _band_text(page, title_bottom, bottom))
    left = page.within_bbox((0, top, split, bottom)).extract_text()
    right = page.within_bbox((split, top, page.width, bottom)).extract_text()
    return left + "\n" + right


def _page_sections(page) -> list[tuple[str | None, str]]:
    """한 쪽을 (소제목, 본문) 목록으로 나눈다. 소제목 앞의 글은 소제목이 None이다."""
    heads = [(l["top"], l["bottom"], l["text"].strip()) for l in page.extract_text_lines()
             if l["text"].strip() in SUBHEADS]
    sections, start, name = [], BODY_TOP, None
    for top, bottom, text in heads:
        sections.append((name, _band_text(page, start, top) if top > start else ""))
        start, name = bottom, text
    sections.append((name, _band_text(page, start, BODY_BOTTOM)))
    return sections


class ConductPdfConverter(DocumentConverter):
    """행동강령 PDF 전용 MarkItDown 변환기."""

    def accepts(self, file_stream, stream_info, **kwargs) -> bool:
        name = unicodedata.normalize("NFC", stream_info.filename or "")
        return name == "행동강령.pdf"

    def convert(self, file_stream, stream_info, **kwargs) -> DocumentConverterResult:
        out = ["# 행동강령"]
        with pdfplumber.open(file_stream) as pdf:
            for item, first, last in CONDUCT_ITEMS:
                out.append(f"## {item}")
                bodies: dict[str | None, list[str]] = {None: []}
                current = None
                for page in pdf.pages[first + 1:last + 2]:
                    for name, text in _page_sections(page):
                        current = name or current  # 소제목 없이 시작하는 쪽은 앞쪽에서 이어진 글
                        bodies.setdefault(current, []).append(text)
                for name, texts in bodies.items():
                    body = _tidy("\n".join(texts)).removeprefix(item + "\n")  # 큰 제목과 겹치는 첫 줄
                    if body and name:
                        out.append(f"### {name}")
                    if body:
                        out.append(body)
        return DocumentConverterResult(markdown="\n\n".join(out))


# ------------------------------------------------------------ 공통 정리 ---

def _is_noise(s: str) -> bool:
    return (s.isdigit() or s == "LG전자(주)" or s.startswith("APCPCWM_")
            or re.fullmatch(r"[A-Z_:]", s) is not None)  # 세로로 찍힌 문서 번호


def _lines(text: str) -> list[str]:
    lines = [re.sub(r"\s+", " ", s).strip() for s in text.splitlines()]
    return [s for s in lines if s and not _is_noise(s)]


def _bullet(s: str) -> str:
    if re.match(r"[•]\s*", s):
        return re.sub(r"^\S\s*", "- ", s)
    if re.match(r"[-–]\s", s):
        return "  - " + s[1:].strip()
    return s


def _tidy(text: str) -> str:
    return "\n".join(_bullet(s) for s in _lines(text))


# ------------------------------------------------------------ 문서별 제목 ---

def _anticorruption(text: str) -> str:
    out, prefix = ["# 뇌물수수 및 부패방지 규정"], ""
    started = False
    for s in _lines(text):
        if s.replace(" ", "") == "부칙":
            prefix = "부칙 "
            continue
        if re.match(r"제\s*\d+\s*장", s) or s in {"총", "칙"}:
            continue
        m = re.match(r"제\s*(\d+)\s*조\s*\((.+?)\)", s)
        if m:
            started = True
            out.append(f"\n## {prefix}제{m.group(1)}조({m.group(2)})\n")
        elif started:
            out.append(_bullet(s))
    return "\n".join(out)


def _ethics(text: str) -> str:
    out, in_chapter = ["# 윤리규범\n"], False
    for s in _lines(text):
        if s == "LG 윤리규범":
            continue
        chapter = re.match(r"제(\d)장\s*(.+)$", s)
        item = re.match(r"(\d)\.\s*(.+)$", s)
        if chapter:
            in_chapter = True
            out.append(f"\n## 제{chapter.group(1)}장 {chapter.group(2)}\n")
        elif item and in_chapter and len(s) < 25:
            out.append(f"\n### {item.group(1)}. {item.group(2)}\n")
        else:
            out.append(_bullet(s))
    return "\n".join(out)


def _tax(text: str) -> str:
    out = []
    for s in _lines(text):
        if s.startswith("LG ELECTRONICS TAX POLICY"):
            out.append(f"# {s}\n")
        elif re.match(r"\d\. [A-Z]", s):
            out.append(f"\n## {s}\n")
        elif re.match(r"\d\) [A-Z]", s):
            out.append(f"\n### {s}\n")
        else:
            out.append(_bullet(s))
    return "\n".join(out)


DOCS = {
    "뇌물수수_및_부패방지_규정.pdf": ("anticorruption", _anticorruption),
    "윤리규범.pdf": ("ethics", _ethics),
    "행동강령.pdf": ("conduct", str),
    "세금정책.pdf": ("tax", _tax),
}


def main() -> None:
    converter = MarkItDown()
    converter.register_converter(ConductPdfConverter(), priority=-1.0)  # 기본 PDF 변환기보다 먼저
    pdfs = {unicodedata.normalize("NFC", p.name): p for p in PDF_DIR.glob("*.pdf")}
    for name, (key, add_headings) in DOCS.items():
        markdown = add_headings(converter.convert(str(pdfs[name])).markdown)
        if not markdown.startswith("# "):  # MarkItDown은 변환기가 실패하면 알리지 않고 기본 변환기로 넘어간다
            raise RuntimeError(f"{name}: 전용 변환기가 실패했습니다.")
        out = OUT_DIR / f"{key}.md"
        out.write_text(markdown.strip() + "\n", encoding="utf-8")
        print(f"{name} → {out.relative_to(ROOT)} ({out.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
