"""美化 pandoc 导出的 Word 文档：中文字体、封面、表格边框、图片居中。

pandoc 负责把 Markdown 转成 Word，但默认样式是英文排版（蓝色标题、无边框表格）。
本脚本用 python-docx 把样式调整为中文文档的习惯。由 build_docs.sh 自动调用。
用法：python scripts/polish_docx.py docs/word/xxx.docx
"""

import sys

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

BLACK = RGBColor(0x1F, 0x2A, 0x37)


def set_font(style, latin, east_asian, size, bold=None):
    """给一个样式同时设置西文字体和中文字体。"""
    style.font.name = latin
    style.font.size = Pt(size)
    style.font.color.rgb = BLACK
    if bold is not None:
        style.font.bold = bold
    r_pr = style.element.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.append(r_fonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs"):
        r_fonts.set(qn(attr), latin)
    r_fonts.set(qn("w:eastAsia"), east_asian)
    # 去掉主题字体的引用，否则上面的设置会被主题覆盖。
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        if r_fonts.get(qn(attr)) is not None:
            del r_fonts.attrib[qn(attr)]


def style_table(table):
    """表格：占满页宽、加细边框、表头加底色。"""
    tbl_pr = table._tbl.tblPr
    width = tbl_pr.find(qn("w:tblW"))
    if width is None:
        width = OxmlElement("w:tblW")
        tbl_pr.append(width)
    width.set(qn("w:type"), "pct")
    width.set(qn("w:w"), "5000")  # 5000 表示 100%

    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        line = OxmlElement(f"w:{edge}")
        line.set(qn("w:val"), "single")
        line.set(qn("w:sz"), "4")
        line.set(qn("w:color"), "9AA3AD")
        borders.append(line)
    old = tbl_pr.find(qn("w:tblBorders"))
    if old is not None:
        tbl_pr.remove(old)
    tbl_pr.append(borders)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER

    for row_index, row in enumerate(table.rows):
        for cell in row.cells:
            if row_index == 0:
                shade = OxmlElement("w:shd")
                shade.set(qn("w:val"), "clear")
                shade.set(qn("w:fill"), "EEF2F6")
                cell._tc.get_or_add_tcPr().append(shade)
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.space_before = Pt(2)
                paragraph.paragraph_format.space_after = Pt(2)
                paragraph.paragraph_format.line_spacing = 1.15
                for run in paragraph.runs:
                    run.font.size = Pt(9.5)
                    if row_index == 0:
                        run.font.bold = True


def polish(path):
    doc = Document(path)

    for section in doc.sections:
        section.left_margin = section.right_margin = Cm(2.6)
        section.top_margin = section.bottom_margin = Cm(2.5)

    # 各样式的字体：(西文字体, 中文字体, 字号, 是否加粗)
    fonts = {
        "Normal": ("Times New Roman", "宋体", 11, None),
        "Body Text": ("Times New Roman", "宋体", 11, None),
        "First Paragraph": ("Times New Roman", "宋体", 11, None),
        "Compact": ("Times New Roman", "宋体", 11, None),
        "Title": ("Arial", "黑体", 24, True),
        "Subtitle": ("Arial", "黑体", 18, False),
        "Author": ("Times New Roman", "楷体", 14, False),
        "Date": ("Times New Roman", "楷体", 14, False),
        "Heading 1": ("Arial", "黑体", 16, True),
        "Heading 2": ("Arial", "黑体", 14, True),
        "Heading 3": ("Arial", "黑体", 12, True),
        "TOC Heading": ("Arial", "黑体", 16, True),
        "Image Caption": ("Times New Roman", "楷体", 10, False),
        "Source Code": ("Menlo", "宋体", 9, None),
    }
    for style in doc.styles:
        if style.name in fonts:
            set_font(style, *fonts[style.name])
        if style.name in ("Body Text", "First Paragraph"):
            style.paragraph_format.line_spacing = 1.4
            style.paragraph_format.space_after = Pt(6)
        if style.name == "Verbatim Char":
            set_font(style, "Menlo", "宋体", 9.5)

    first_heading_done = False
    for paragraph in doc.paragraphs:
        name = paragraph.style.name
        if name == "Title":
            paragraph.paragraph_format.space_before = Pt(170)  # 封面标题下移
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif name in ("Subtitle", "Author", "Date"):
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.space_before = Pt(60 if name == "Author" else 12)
            if name == "Date":
                paragraph.add_run().add_break(WD_BREAK.PAGE)  # 封面之后另起一页
        elif name == "Heading 1" and not first_heading_done:
            paragraph.paragraph_format.page_break_before = True  # 正文从新的一页开始
            first_heading_done = True
        elif name in ("Captioned Figure", "Image Caption", "Figure"):
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        # 只含一张图片的段落也居中
        if paragraph._p.findall(".//" + qn("w:drawing")) and not paragraph.text.strip():
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER

    for table in doc.tables:
        style_table(table)

    doc.save(path)
    print("已美化", path)


if __name__ == "__main__":
    for file_path in sys.argv[1:]:
        polish(file_path)
