"""Native Word formatting for authored blocks. Legacy atoms use their existing exporter."""

from __future__ import annotations

import re

from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor
from docx.opc.constants import RELATIONSHIP_TYPE as RT

from . import core as rd


def field(parent, name, **values):
    elem = OxmlElement("w:" + name)
    for key, v in values.items():
        elem.set(qn("w:" + key), str(v))
    parent.append(elem)
    return elem


def attrs(node):
    return node.get("attrs") or {}


def number(value, low=0, high=300):
    try:
        n = float(value)
        if low <= n <= high:
            return n
    except (ValueError, TypeError):
        pass


def rgb(value):
    if re.fullmatch(r"#[0-9a-fA-F]{6}", str(value)):
        return value[1:]
    nums = re.fullmatch(r"rgb\(\s*(\d+),\s*(\d+),\s*(\d+)\s*\)", str(value))
    if nums and all(int(x) <= 255 for x in nums.groups()):
        return "".join(f"{int(x):02x}" for x in nums.groups())


def paragraph_format(p, a):
    align = {
        "center": WD_ALIGN_PARAGRAPH.CENTER,
        "left": WD_ALIGN_PARAGRAPH.LEFT,
        "right": WD_ALIGN_PARAGRAPH.RIGHT,
        "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
    }.get(str(a.get("textAlign")))
    if align is not None:
        p.alignment = align
    f = p.paragraph_format
    for key, attr in (
        ("spaceBefore", "space_before"),
        ("spaceAfter", "space_after"),
        ("firstIndent", "first_line_indent"),
        ("leftIndent", "left_indent"),
    ):
        length = number(a.get(key), -120 if key == "firstIndent" else 0)
        if length is not None:
            setattr(f, attr, Pt(length))
    if a.get("guardLines") is not None:
        f.widow_control = bool(a["guardLines"])
    if a.get("keepNext"):
        f.keep_with_next = True
    if a.get("keepLines"):
        f.keep_together = True
    line = str(a.get("leading") or "")
    if line.endswith("pt") and (val := number(line[:-2], 1)):
        f.line_spacing = Pt(val)
    elif val := number(line, 0.5, 6):
        f.line_spacing = val


def rich_run(p, run, marks):
    for m in marks:
        typ, a = m.get("type"), attrs(m)
        if typ in ("italic", "bold", "underline", "strike", "superscript", "subscript"):
            setattr(run.font, typ, True)
        elif typ == "code":
            run.font.name = "Menlo"
        elif typ == "link":
            href = a.get("href", "")
            if isinstance(href, str) and re.match(r"^(https?://|mailto:)", href, re.I):
                link = field(p._p, "hyperlink")
                link.set(
                    qn("r:id"), p.part.relate_to(href, RT.HYPERLINK, is_external=True)
                )
                link.append(run._r)
                run.font.underline = True
        elif typ == "highlight":
            field(run._r.get_or_add_rPr(), "shd", fill=rgb(a.get("color")) or "FFFF00")
        elif typ == "textStyle":
            if color := rgb(a.get("color")):
                run.font.color.rgb = RGBColor.from_string(color)
            family = str(a.get("fontFamily") or "").split(",")[0].strip(" \"'")
            if re.fullmatch(r"[\w .-]{1,80}", family):
                rd._set_run_font(run, family)
            size = str(a.get("fontSize", ""))
            if size.endswith(("px", "pt")) and (value := number(size[:-2], 1)):
                run.font.size = Pt(value * (0.75 if size.endswith("px") else 1))


def paragraph(p, node):
    paragraph_format(p, attrs(node))
    for child in node.get("content", []):
        typ = child["type"]
        if typ == "text":
            before = len(p.runs)
            rd._append_fragments(p, [("text", child.get("text", ""))])
            for r in p.runs[before:]:
                rich_run(p, r, child.get("marks", []))
        elif typ == "inlineMath":
            rd._append_math(p, attrs(child).get("latex", ""))
        elif typ == "hardBreak":
            p.add_run().add_break()
        elif typ == "citationRef":
            parser = rd._DocxBlockParser()
            parser.feed("<p>" + rd._tiptap_node_to_html(child) + "</p>")
            parser._flush()
            for _, fragments, _ in parser.blocks:
                rd._append_fragments(p, fragments)
        else:
            p.add_run(rd.html_to_text(rd._tiptap_node_to_html(child)))


def numbering(doc, ordered, depth, start):
    root = doc.part.numbering_part.element
    key = (
        max(
            (
                int(x.get(qn("w:abstractNumId")))
                for x in root.findall(qn("w:abstractNum"))
            ),
            default=-1,
        )
        + 1
    )
    template = OxmlElement("w:abstractNum")
    template.set(qn("w:abstractNumId"), str(key))
    root.insert_element_before(template, "w:num")
    level = field(template, "lvl", ilvl=0)
    field(level, "start", val=start)
    field(level, "numFmt", val="decimal" if ordered else "bullet")
    field(level, "lvlText", val="%1." if ordered else "•")
    field(level, "lvlJc", val="left")
    props = field(level, "pPr")
    pos = 360 * (depth + 1)
    field(field(props, "tabs"), "tab", val="num", pos=pos)
    field(props, "ind", left=pos, hanging=360)
    return root.add_num(key).numId


def write_list(target, node, depth=0):
    start = number(attrs(node).get("start", 1), 0, 1000000)
    num = numbering(
        target, node["type"] == "orderedList", depth, 1 if start is None else int(start)
    )
    for item in node.get("content", []):
        for i, child in enumerate(item.get("content", [])):
            if child["type"] in ("orderedList", "bulletList"):
                write_list(target, child, depth + 1)
                continue
            p = target.add_paragraph(style="OpenClass Body Text")
            if i == 0:
                pr = p._p.get_or_add_pPr().get_or_add_numPr()
                pr.get_or_add_ilvl().val = 0
                pr.get_or_add_numId().val = num
            else:
                p.paragraph_format.left_indent = Pt(18 * (depth + 1))
            paragraph(p, child)


def write_table(target, node, picture):
    rows = node.get("content", [])
    grid, occupied = [], {}
    width = 0
    for i, row in enumerate(rows):
        col = 0
        for c in row.get("content", []):
            while occupied.get(col, 0) > i:
                col += 1
            a = attrs(c)
            w = int(number(a.get("colspan"), 1, 512) or 1)
            h = min(len(rows) - i, int(number(a.get("rowspan"), 1, 5000) or 1))
            for j in range(col, col + w):
                occupied[j] = i + h
            grid.append((i, col, h, w, c))
            col += w
        width = max(width, col)
    if not width:
        return
    if width * len(rows) > 100000:
        raise ValueError("Word table exceeds the export limit")
    table = target.add_table(rows=len(rows), cols=width)
    table.style = "Table Grid"
    raw = table._cells
    for i, j, h, w, c in grid:
        cell = raw[i * width + j]
        if h > 1 or w > 1:
            cell = cell.merge(raw[(i + h - 1) * width + j + w - 1])
        widths=attrs(c).get("colwidth")
        if isinstance(widths,list) and len(widths)==w and all(number(v,1,4000) for v in widths):
            table.autofit=False
            for offset,v in enumerate(widths):
                table.columns[j+offset].width=Pt(float(v)*0.75)
            cell.width=Pt(sum(map(float,widths))*0.75)
        if fill := rgb(attrs(c).get("cellFill")):
            field(cell._tc.get_or_add_tcPr(), "shd", fill=fill)
        is_head = c["type"] == "tableHeader"
        if i == 0 and is_head:
            rd._set_table_row_flag(table.rows[i], "tblHeader")
        rd._set_table_row_flag(table.rows[i], "cantSplit")
        for k, block in enumerate(c.get("content", [])):
            p = cell.add_paragraph() if k else cell.paragraphs[0]
            if block["type"] == "image":
                picture(block, p)
            elif block["type"] == "blockMath":
                rd._append_math(p, attrs(block).get("latex", ""), display=True)
            elif block["type"] in ("table", "orderedList", "bulletList", "blockquote"):
                p.add_run(rd.html_to_text(rd._tiptap_node_to_html(block)))
            else:
                paragraph(p, block)
            p.paragraph_format.keep_together = True
            if i + 1 < len(rows) and (is_head or len(rows) <= 4):
                p.paragraph_format.keep_with_next = True
            if is_head:
                for run in p.runs:
                    run.bold = True


def block_stream(document, original, html):
    """Interleave edited objects and existing equation, code and illustration projections."""
    nodes = document.content_json.get("content", [])
    rich = {"orderedList", "bulletList", "table", "image"}

    def native(n):
        k = n["type"]
        if k in rich:
            return True
        if k not in ("heading", "paragraph"):
            return False
        return any(
            v is not None
            for key, v in attrs(n).items()
            if key
            in (
                "outlineNumber",
                "textAlign",
                "leading",
                "firstIndent",
                "leftIndent",
                "spaceBefore",
                "spaceAfter",
                "keepLines",
                "keepNext",
                "guardLines",
            )
        ) or any(
            c.get("marks") or c.get("type") == "hardBreak" for c in n.get("content", [])
        )

    if (
        not nodes
        or not any(native(n) for n in nodes)
        or (
            html != document.content_html.strip()
            and rd._html_has_visible_raw_math_text(document.content_html)
        )
    ):
        return original
    result = []
    for node in nodes:
        if native(node):
            result.append(("native", [], node))
        else:
            parser = rd._DocxBlockParser()
            parser.feed(rd._tiptap_node_to_html(node))
            parser._flush()
            result.extend(parser.blocks)
    return rd._normalize_fenced_docx_blocks(result)


def render_block(target, node, picture):
    k = node["type"]
    if k in ("bulletList", "orderedList"):
        write_list(target, node)
    elif k == "table":
        write_table(target, node, picture)
    elif k == "image":
        picture(node, target.add_paragraph())
    else:
        if k == "heading":
            p = target.add_heading(
                "", level=int(number(attrs(node).get("level"), 1, 6) or 1)
            )
            p.paragraph_format.keep_with_next = True
        else:
            p = target.add_paragraph(style="OpenClass Body Text")
        if k == "heading" and re.fullmatch(
            r"[0-9.]{1,48}", str(attrs(node).get("outlineNumber") or "")
        ):
            p.add_run(attrs(node)["outlineNumber"] + "　")
        paragraph(p, node)
