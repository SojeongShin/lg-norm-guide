"""규정 PDF(데이터/*.pdf)를 MarkItDown으로 Markdown(corpus/*.md)으로 변환한다.

    pip install "markitdown[pdf]"
    python scripts/convert_docs.py

변환 뒤에 머리글·쪽 번호 같은 잔여물을 지우고, 조항 제목을 Markdown 제목으로 바꾼다.
rag.py는 이 제목을 기준으로 문서를 조항 단위로 나눈다.

행동강령은 2단 편집이라 MarkItDown 기본 변환기를 쓰면 본문을 표로 잘못 인식해 좌우 단의
문장이 섞인다. 그래서 단을 나눠 읽는 전용 변환기(ConductPdfConverter)를 MarkItDown에 등록해 쓴다.
줄 끝에서 낱말이 잘리는 행동강령과 윤리규범은 PDF에 남은 공백을 보고 낱말을 다시 잇는다.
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


def _starts_block(s: str) -> bool:
    """글머리표, 번호, 대괄호 제목처럼 앞줄에 이어 붙이면 안 되는 줄인지 본다."""
    return re.match(r"[*•\uf0b7\uf06c\uf09f\[]|[-–]|\d+[.)]\s|제\s*\d+\s*[장조]", s.strip()) is not None


def _region_text(region) -> str:
    """영역의 글을 읽으면서 PDF 줄바꿈으로 잘린 문장을 잇는다.

    PDF에는 낱말 사이에서 줄이 바뀔 때만 줄 끝에 공백이 남아 있다. 공백이 있으면 띄어서, 없으면
    붙여서 잇는다. 줄이 오른쪽 끝까지 차지 않으면 문단이 끝난 것으로 보고 잇지 않는다.
    """
    rows: list[list[dict]] = []
    upright = [c for c in region.chars if c["upright"]]  # 세로로 찍힌 문서 번호는 뺀다
    for c in sorted(upright, key=lambda c: (c["top"] + c["bottom"]) / 2):
        mid = (c["top"] + c["bottom"]) / 2
        if rows and abs(mid - (rows[-1][0]["top"] + rows[-1][0]["bottom"]) / 2) < 4:
            rows[-1].append(c)
        else:
            rows.append([c])
    lines = []
    for row in rows:
        row.sort(key=lambda c: c["x0"])
        text = "".join(c["text"] for c in row)
        solid = [c for c in row if c["text"].strip()]
        if solid:
            lines.append((text, solid[-1]["x1"], solid[-1]["fontname"], solid[-1]["size"]))
    right = max((x for _, x, _, _ in lines), default=0)
    left = min((c["x0"] for c in upright if c["text"].strip()), default=0)

    out = ""
    for i, (text, x1, font, size) in enumerate(lines):
        out += text.strip()
        if i + 1 == len(lines):
            break
        following, _, next_font, next_size = lines[i + 1]
        spaced, full = text.endswith(" "), x1 > right - size
        short = x1 < left + (right - left) * 0.6  # 소제목처럼 짧은 줄
        if re.match(r"(의|에|를|을|은|는|와|과|에는)\s", following):  # 조사는 앞말에 붙인다
            out = out + following.split()[0]
            following = following.split(maxsplit=1)[1] if " " in following.strip() else ""
            lines[i + 1] = (following, *lines[i + 1][1:])
            out += " "
            continue
        sentence_end = re.search(r"[.?!:;”]\s*$", text) is not None
        if _starts_block(following) or font != next_font or abs(size - next_size) > 0.5:
            out += "\n"
        elif spaced and not short and not (sentence_end and not full):
            out += " "
        elif not spaced and full and not sentence_end:
            pass
        else:
            out += "\n"
    return out


def _band_text(page, top: float, bottom: float) -> str:
    """세로 구간 하나의 글을 읽는다. 2단이면 왼쪽 단을 다 읽고 오른쪽 단을 읽는다."""
    band = page.within_bbox((0, top, page.width, bottom))
    words = band.extract_words()
    bullets = [w["x0"] for w in words if w["text"].startswith("•")]
    if not bullets or max(bullets) - min(bullets) < COLUMN_GAP:
        return _region_text(band)
    split = min(x for x in bullets if x - min(bullets) >= COLUMN_GAP) - 4
    crossing = [w for w in words if w["x0"] < split - 1 and w["x1"] > split + 1]
    if crossing:  # 단 위에 가로로 놓인 제목
        title_bottom = max(w["bottom"] for w in crossing)
        if title_bottom > min(w["top"] for w in words) + 80:
            raise ValueError(f"{page.page_number}쪽: 단 경계를 넘는 글 {[w['text'] for w in crossing]}")
        return (page.within_bbox((0, top, page.width, title_bottom)).extract_text() + "\n"
                + _band_text(page, title_bottom, bottom))
    left = _region_text(page.within_bbox((0, top, split, bottom)))
    right = _region_text(page.within_bbox((split, top, page.width, bottom)))
    runs_on = not re.search(r"[.?!:;”]$", left.strip()) and not _starts_block(right)
    return left + (" " if runs_on else "\n") + right  # 왼쪽 단에서 끝나지 않은 문장은 오른쪽 단으로 잇는다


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


class EthicsPdfConverter(DocumentConverter):
    """윤리규범 PDF 전용 MarkItDown 변환기. 줄 끝에서 잘린 낱말을 잇는다."""

    def accepts(self, file_stream, stream_info, **kwargs) -> bool:
        return unicodedata.normalize("NFC", stream_info.filename or "") == "윤리규범.pdf"

    def convert(self, file_stream, stream_info, **kwargs) -> DocumentConverterResult:
        with pdfplumber.open(file_stream) as pdf:
            text = "\n".join(_region_text(page) for page in pdf.pages)
        return DocumentConverterResult(markdown=text)


class ConductPdfConverter(DocumentConverter):
    """행동강령 PDF 전용 MarkItDown 변환기. 2단 본문을 단별로 읽는다."""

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


def _append(out: list[str], s: str) -> None:
    """본문 줄을 더한다. 앞줄의 문장이 끝나지 않았으면 이어 붙인다(낱말 단위로 줄이 바뀌는 문서용)."""
    prev = out[-1] if out else ""
    heading = prev.lstrip().startswith("#") or prev.endswith("]") or re.match(r"\d\. .{1,18}$", prev)
    if prev and not heading and not _starts_block(s) and not re.search(r"[.:]$", prev):
        out[-1] = prev + " " + s
    else:
        out.append(_bullet(s))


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
            _append(out, s)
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
            _append(out, s)
    return "\n".join(out)


DOCS = {
    "뇌물수수_및_부패방지_규정.pdf": ("anticorruption", _anticorruption),
    "윤리규범.pdf": ("ethics", _ethics),
    "행동강령.pdf": ("conduct", str),
    "세금정책.pdf": ("tax", _tax),
}


def main() -> None:
    converter = MarkItDown()
    for custom in (ConductPdfConverter(), EthicsPdfConverter()):
        converter.register_converter(custom, priority=-1.0)  # 기본 PDF 변환기보다 먼저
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
