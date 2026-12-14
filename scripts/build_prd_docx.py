from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "prd" / "PRD_v1.0_full.md"
OUTPUT = ROOT / "deliverables" / "智能简历筛选与招聘助手_PRD_v1.0.docx"

BODY_FONT = "Microsoft YaHei"
CODE_FONT = "Consolas"
DARK_BLUE = "1F4E79"
MID_BLUE = "2E75B6"
LIGHT_BLUE = "D9EAF7"
LIGHT_GRAY = "F2F2F2"
BORDER_GRAY = "D9D9D9"


def set_run_font(run, name=BODY_FONT, size=10.5, bold=None, color=None):
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), name)
    run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    return run


def set_cell_shading(cell, fill):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.append(shd)
    shd.set(qn("w:fill"), fill)


def set_cell_margins(cell, top=80, start=80, bottom=80, end=80):
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    tc_mar = tc_pr.first_child_found_in("w:tcMar")
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for m, v in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = tc_mar.find(qn(f"w:{m}"))
        if node is None:
            node = OxmlElement(f"w:{m}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(v))
        node.set(qn("w:type"), "dxa")


def set_table_borders(table, color=BORDER_GRAY, size="6"):
    tbl_pr = table._tbl.tblPr
    borders = tbl_pr.first_child_found_in("w:tblBorders")
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        tbl_pr.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        tag = f"w:{edge}"
        element = borders.find(qn(tag))
        if element is None:
            element = OxmlElement(tag)
            borders.append(element)
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), size)
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), color)


def set_repeat_table_header(row):
    tr_pr = row._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)


def add_page_number(paragraph):
    run = paragraph.add_run()
    fld_char1 = OxmlElement("w:fldChar")
    fld_char1.set(qn("w:fldCharType"), "begin")
    instr_text = OxmlElement("w:instrText")
    instr_text.set(qn("xml:space"), "preserve")
    instr_text.text = "PAGE"
    fld_char2 = OxmlElement("w:fldChar")
    fld_char2.set(qn("w:fldCharType"), "end")
    run._r.append(fld_char1)
    run._r.append(instr_text)
    run._r.append(fld_char2)
    set_run_font(run, size=8.5, color="777777")


def add_paragraph_bottom_border(paragraph, color=BORDER_GRAY):
    p_pr = paragraph._p.get_or_add_pPr()
    p_bdr = p_pr.find(qn("w:pBdr"))
    if p_bdr is None:
        p_bdr = OxmlElement("w:pBdr")
        p_pr.append(p_bdr)
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "8")
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color)
    p_bdr.append(bottom)


LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
INLINE_RE = re.compile(r"(\*\*.*?\*\*|`[^`]+`)")


def clean_text(text: str) -> str:
    text = LINK_RE.sub(lambda m: m.group(1), text)
    text = text.replace("<br>", " ")
    return text.strip()


def add_inline(paragraph, text: str, base_size=10.5, color=None):
    text = clean_text(text)
    pos = 0
    for match in INLINE_RE.finditer(text):
        if match.start() > pos:
            set_run_font(paragraph.add_run(text[pos:match.start()]), size=base_size, color=color)
        token = match.group(0)
        if token.startswith("**") and token.endswith("**"):
            set_run_font(paragraph.add_run(token[2:-2]), size=base_size, bold=True, color=color)
        elif token.startswith("`") and token.endswith("`"):
            set_run_font(paragraph.add_run(token[1:-1]), name=CODE_FONT, size=max(8.5, base_size - 1.0), color=color)
        pos = match.end()
    if pos < len(text):
        set_run_font(paragraph.add_run(text[pos:]), size=base_size, color=color)


def add_code_block(doc, lines):
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.left_indent = Cm(0.25)
    paragraph.paragraph_format.right_indent = Cm(0.25)
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.space_after = Pt(6)
    paragraph.paragraph_format.line_spacing = 1.0
    paragraph.paragraph_format.keep_together = False
    run = paragraph.add_run("\n".join(lines))
    set_run_font(run, name=CODE_FONT, size=8.3, color="333333")
    p_pr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), LIGHT_GRAY)
    p_pr.append(shd)
    add_paragraph_bottom_border(paragraph)


def split_table_row(line):
    return [clean_text(cell) for cell in line.strip().strip("|").split("|")]


def add_table(doc, rows):
    if not rows:
        return
    header = split_table_row(rows[0])
    data = [split_table_row(row) for row in rows[1:] if row.strip()]
    data = [r for r in data if not all(re.fullmatch(r':?-{3,}:?', c.strip()) for c in r)]
    cols = max(len(r) for r in [header] + data)
    table = doc.add_table(rows=1, cols=cols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    set_table_borders(table)
    hdr = table.rows[0]
    set_repeat_table_header(hdr)
    for i in range(cols):
        cell = hdr.cells[i]
        cell.text = ""
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        set_cell_shading(cell, DARK_BLUE)
        set_cell_margins(cell)
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        add_inline(p, header[i] if i < len(header) else "", base_size=8.8, color="FFFFFF")
        for run in p.runs:
            run.bold = True
    for row_values in data:
        row = table.add_row()
        for i in range(cols):
            cell = row.cells[i]
            cell.text = ""
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
            set_cell_margins(cell)
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.0
            add_inline(p, row_values[i] if i < len(row_values) else "", base_size=8.5)
    doc.add_paragraph().paragraph_format.space_after = Pt(0)


def setup_styles(doc):
    normal = doc.styles["Normal"]
    normal.font.name = BODY_FONT
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), BODY_FONT)
    normal.font.size = Pt(10.5)
    normal.paragraph_format.line_spacing = 1.12
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(6)

    for style_name, size, color, before, after in (
        ("Title", 24, DARK_BLUE, 0, 12),
        ("Heading 1", 16, DARK_BLUE, 16, 7),
        ("Heading 2", 13, MID_BLUE, 12, 5),
        ("Heading 3", 11.2, "444444", 9, 4),
        ("Heading 4", 10.5, "555555", 7, 3),
    ):
        style = doc.styles[style_name]
        style.font.name = BODY_FONT
        style._element.rPr.rFonts.set(qn("w:eastAsia"), BODY_FONT)
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string(color)
        style.font.bold = style_name != "Title"
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.keep_with_next = True

    title = doc.styles["Title"]
    for border in title.element.xpath("./w:pPr/w:pBdr/w:bottom"):
        border.set(qn("w:val"), "nil")


def add_cover(doc):
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(70)
    set_run_font(paragraph.add_run("智能体应用实践课程项目"), size=12, color=MID_BLUE, bold=True)

    title = doc.add_paragraph(style="Title")
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_before = Pt(58)
    set_run_font(title.add_run("智能简历筛选与招聘助手"), size=24, bold=True, color=DARK_BLUE)

    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.paragraph_format.space_after = Pt(42)
    set_run_font(subtitle.add_run("产品需求文档（PRD）v1.0"), size=16, color="555555", bold=True)

    lines = [
        ("项目负责人 / 技术负责人", "杨英杰"),
        ("团队成员", "杨英杰、王鑫钰、张淑涵、杜旭娜、靳尧玮"),
        ("文档状态", "课程评审版"),
        ("日期", "2026-12-14"),
        ("GitHub", "https://github.com/zhayangyu520/resume-screening-agent"),
    ]
    for label, value in lines:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(5)
        set_run_font(p.add_run(f"{label}："), size=10.5, bold=True, color="444444")
        set_run_font(p.add_run(value), size=10.5, color="444444")

    note = doc.add_paragraph()
    note.alignment = WD_ALIGN_PARAGRAPH.CENTER
    note.paragraph_format.space_before = Pt(50)
    set_run_font(note.add_run("本文件用于课程项目需求评审，所有性能与评测数据均为设计目标，最终以实测报告为准。"), size=9, color="777777")
    doc.add_page_break()


def add_toc(doc, source_lines):
    p = doc.add_paragraph(style="Heading 1")
    add_inline(p, "目录", base_size=16)
    entries = []
    in_appendix = False
    for line in source_lines:
        if line.startswith("# 技术附录"):
            entries.append(line[2:].strip())
            in_appendix = True
            continue
        if in_appendix:
            continue
        if line.startswith("## ") and re.match(r"##\s+\d+\.", line):
            entries.append(line[3:].strip())
    for entry in entries:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.35)
        p.paragraph_format.space_after = Pt(3)
        set_run_font(p.add_run("• "), size=9.8, color=MID_BLUE, bold=True)
        set_run_font(p.add_run(entry), size=9.8, color="333333")
    doc.add_page_break()


def add_header_footer(doc):
    section = doc.sections[0]
    section.different_first_page_header_footer = True

    header = section.header
    p = header.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    set_run_font(p.add_run("智能简历筛选与招聘助手  |  PRD v1.0"), size=8.5, color="777777")
    add_paragraph_bottom_border(p)

    footer = section.footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    set_run_font(p.add_run("课程项目文档"), size=8.5, color="777777")
    tab = OxmlElement("w:ptab")
    tab.set(qn("w:alignment"), "right")
    tab.set(qn("w:relativeTo"), "margin")
    tab.set(qn("w:leader"), "none")
    p.add_run()._r.append(tab)
    add_page_number(p)


def build():
    source = SOURCE.read_text(encoding="utf-8")
    lines = source.splitlines()
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(1.8)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(2.0)

    doc.core_properties.title = "智能简历筛选与招聘助手 PRD v1.0"
    doc.core_properties.author = "杨英杰"
    doc.core_properties.subject = "课程项目产品需求文档"

    setup_styles(doc)
    add_header_footer(doc)
    add_cover(doc)
    add_toc(doc, lines)

    start = False
    i = 0
    in_code = False
    code_lines = []
    table_lines = []

    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip()

        if not start:
            if line.startswith("## 1. 文档信息"):
                start = True
            else:
                i += 1
                continue

        if in_code:
            if line.strip().startswith("```"):
                add_code_block(doc, code_lines)
                code_lines = []
                in_code = False
            else:
                code_lines.append(raw)
            i += 1
            continue

        if line.strip().startswith("```"):
            in_code = True
            i += 1
            continue

        if table_lines:
            if line.strip().startswith("|"):
                table_lines.append(line)
                i += 1
                continue
            add_table(doc, table_lines)
            table_lines = []

        if line.strip().startswith("|"):
            table_lines = [line]
            i += 1
            continue

        stripped = line.strip()

        if stripped == "---" or not stripped:
            i += 1
            continue

        if line.strip() == "## 14. 待定与后续冻结":
            doc.add_page_break()

        if line.startswith("# 技术附录"):
            doc.add_page_break()
            p = doc.add_paragraph(style="Heading 1")
            add_inline(p, line[2:].strip(), base_size=16)
            i += 1
            continue

        heading_match = re.match(r"^(#{2,5})\s+(.*)$", line)
        if heading_match:
            level = len(heading_match.group(1)) - 1
            style = f"Heading {level}"
            p = doc.add_paragraph(style=style)
            add_inline(p, heading_match.group(2), base_size={1: 16, 2: 13, 3: 11.2, 4: 10.5}.get(level, 10.5))
            i += 1
            continue

        if stripped.startswith(">"):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.4)
            p.paragraph_format.space_after = Pt(4)
            add_inline(p, stripped.lstrip(">").strip(), base_size=9.5, color="666666")
            i += 1
            continue

        bullet_match = re.match(r"^-\s+(.*)$", line)
        if bullet_match:
            p = doc.add_paragraph(style="List Bullet")
            p.paragraph_format.space_after = Pt(3)
            add_inline(p, bullet_match.group(1))
            i += 1
            continue

        num_match = re.match(r"^(\d+)\.\s+(.*)$", line)
        if num_match:
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.55)
            p.paragraph_format.first_line_indent = Cm(-0.45)
            p.paragraph_format.space_after = Pt(3)
            add_inline(p, f"{num_match.group(1)}. {num_match.group(2)}")
            i += 1
            continue

        p = doc.add_paragraph()
        add_inline(p, line)
        i += 1

    if table_lines:
        add_table(doc, table_lines)
    if code_lines:
        add_code_block(doc, code_lines)

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUTPUT)
    print(OUTPUT)


if __name__ == "__main__":
    build()
