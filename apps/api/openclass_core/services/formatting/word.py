"""Native continuous sections, with one consistent column width calculation for figures."""

from docx.enum.section import WD_SECTION
from docx.oxml.ns import qn
from docx.shared import Mm
from .layout import gap


def set_columns(section, count, settings):
    cols = section._sectPr.find(qn("w:cols"))
    if cols is None:
        from docx.oxml import OxmlElement

        cols = OxmlElement("w:cols")
        section._sectPr.append(cols)
    cols.set(qn("w:num"), str(count))
    cols.set(qn("w:space"), str(Mm(gap(settings)).twips))


def new_section(target, count, settings, force_page=False):
    section = target.add_section(
        WD_SECTION.NEW_PAGE if force_page else WD_SECTION.CONTINUOUS
    )
    set_columns(section, count, settings)


def flow_stream(document, original, html):
    from ..rich_document.word_layout import block_stream
    from ..rich_document import core
    from .layout import has_flow, sections

    if not has_flow(document):
        yield from block_stream(document, original, html)
        return
    previous = document.page_settings.columns
    for count, node in sections(document):
        attrs = node.get("attrs") or {}
        br = attrs.get("breakBefore")
        if count != previous:
            yield "flowSection", [], {"count": count, "page": br == "page"}
            previous = count
        elif br in ("column", "page"):
            yield "flowBreak", [], {"break": br}
        part = {"type": "doc", "content": [node]}
        source = core.tiptap_doc_to_html(part)
        parser = core._DocxBlockParser()
        parser.feed(source)
        parser._flush()
        item = document.model_copy(
            update={"content_json": part, "content_html": source}
        )
        yield from block_stream(item, parser.blocks, source)


def word_sections(source, story, parts):
    """Read a section's properties at the paragraph ending it, not at the next paragraph."""
    from docx.text.paragraph import Paragraph
    from ..rich_document.word_import import word_attr

    sections = list(source.sections)
    counts = []
    for section in sections:
        count = word_attr(section._sectPr, "cols", "num", default="1")
        if count not in ("1", "2"):
            raise ValueError("Unsupported Word section columns")
        counts.append(int(count))
    if len(sections) < 2:
        return story.blocks(parts)
    batch, out, index = [], [], 0

    def flush():
        nonlocal index
        items = story.blocks(batch)
        batch.clear()
        if items and index:
            attrs = items[0].setdefault("attrs", {})
            attrs["sectionColumns"] = counts[index]
            if sections[index].start_type != WD_SECTION.CONTINUOUS:
                attrs["breakBefore"] = "page"
        out.extend(items)
        index += 1

    for part in parts:
        end = (
            isinstance(part, Paragraph)
            and part._p.find("w:pPr/w:sectPr", part._p.nsmap) is not None
        )
        if not end or part.text or part._p.xpath(".//w:drawing|.//m:oMath"):
            batch.append(part)
        if end:
            flush()
    if batch:
        if index >= len(counts):
            raise ValueError("Unmatched Word section boundary")
        flush()
    return out
