"""
업로드 문서에서 텍스트 추출
지원 형식: .pptx / .docx / .xlsx
"""
import io
from pathlib import Path


def extract_text(filename: str, content: bytes) -> str:
    ext = Path(filename).suffix.lower()
    parsers = {".pptx": _parse_pptx, ".docx": _parse_docx, ".xlsx": _parse_xlsx,
               ".xls": _parse_xls, ".pdf": _parse_pdf, ".txt": _parse_txt}
    if ext not in parsers:
        raise ValueError("지원하지 않는 파일 형식입니다.")
    text = parsers[ext](content).strip()
    if not text:
        raise ValueError("추출 가능한 텍스트가 없습니다. 스캔 문서는 OCR 처리 후 업로드하세요.")
    return text


def _parse_txt(content):
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("텍스트 인코딩을 확인하세요 (UTF-8 또는 CP949).")


def _parse_pdf(content):
    from pypdf import PdfReader
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(content)).pages)


def _parse_xls(content):
    import xlrd
    workbook = xlrd.open_workbook(file_contents=content)
    return "\n".join(" | ".join(str(cell) for cell in sheet.row_values(row) if str(cell).strip())
                     for sheet in workbook.sheets() for row in range(sheet.nrows))


def _parse_pptx(content: bytes) -> str:
    from pptx import Presentation

    prs = Presentation(io.BytesIO(content))
    lines = []
    for i, slide in enumerate(prs.slides, 1):
        slide_texts = []
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue
            for para in shape.text_frame.paragraphs:
                text = para.text.strip()
                if text:
                    slide_texts.append(text)
        if slide_texts:
            lines.append(f"[슬라이드 {i}]")
            lines.extend(slide_texts)
    return "\n".join(lines)


def _parse_docx(content: bytes) -> str:
    from docx import Document

    doc = Document(io.BytesIO(content))
    lines = []

    # 본문 단락
    for para in doc.paragraphs:
        text = para.text.strip()
        if text:
            # 스타일로 헤더 구분
            style = para.style.name if para.style else ""
            prefix = "## " if "Heading" in style else ""
            lines.append(prefix + text)

    # 테이블
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                lines.append(" | ".join(cells))

    return "\n".join(lines)


def _parse_xlsx(content: bytes) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    lines = []
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        lines.append(f"[시트: {sheet_name}]")
        for row in ws.iter_rows(values_only=True):
            cells = [str(c) for c in row if c is not None and str(c).strip()]
            if cells:
                lines.append(" | ".join(cells))
    return "\n".join(lines)
