"""Convert a Word main story in reading order. Never dereference external images."""

from __future__ import annotations

from base64 import b64encode
from io import BytesIO
import re
from zipfile import ZipFile

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from PIL import Image

from openclass_core.models import BoardDocument
from .core import rebuild_document_from_content_json


def local(el):
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


def word_attr(el, path, name="val", default=""):
    child = (
        el.find("/".join(qn("w:" + part) for part in path.split("/")))
        if el is not None
        else None
    )
    return child.get(qn("w:" + name), default) if child is not None else default


def latex(el):
    """Read native OMML expressions, including the structures emitted by latex_to_omml."""
    key = local(el)
    if key.endswith("Pr") or key in {"ctrlPr", "argPr"}:
        return ""
    if key == "t":
        text = el.text or ""
        return re.sub(
            r"([#$%&_{}])", r"\\\1", text.replace("−", "-").replace("×", r"\times ")
        )

    def part(name):
        return "".join(latex(c) for c in el if local(c) == name)

    def prop(name, default):
        val = el.find(".//" + qn("m:" + key + "Pr") + "/" + qn("m:" + name))
        return val.get(qn("m:val"), default) if val is not None else default

    if key == "f":
        return r"\frac{" + part("num") + "}{" + part("den") + "}"
    if key == "rad":
        deg = part("deg")
        return r"\sqrt" + ("[" + deg + "]" if deg else "") + "{" + part("e") + "}"
    if key in ("sSub", "sSup", "sSubSup", "sPre", "nary"):
        sub, sup = part("sub"), part("sup")
        scripts = ("_{" + sub + "}" if sub else "") + ("^{" + sup + "}" if sup else "")
        if key == "nary":
            op = prop("chr", "∫")
            return (
                {"∑": r"\sum", "∫": r"\int", "∏": r"\prod"}.get(op, op)
                + scripts
                + " "
                + part("e")
            )
        return (
            ("{}" + scripts + part("e"))
            if key == "sPre"
            else "{" + part("e") + "}" + scripts
        )
    if key in ("limLow", "limUpp"):
        return (
            "{"
            + part("e")
            + "}"
            + ("_" if key == "limLow" else "^")
            + "{"
            + part("lim")
            + "}"
        )
    if key == "d":

        def delim(name, default):
            v = prop(name, default)
            return "\\" + v if v in ("{", "}") else v

        return (
            delim("begChr", "(")
            + prop("sepChr", "|").join(latex(c) for c in el if local(c) == "e")
            + delim("endChr", ")")
        )
    if key in ("m", "eqArr"):
        rows = [
            " & ".join(latex(e) for e in c if local(e) == "e")
            if local(c) == "mr"
            else latex(c)
            for c in el
            if local(c) in ("mr", "e")
        ]
        return r"\begin{matrix}" + r"\\".join(rows) + r"\end{matrix}"
    if key in ("bar", "acc"):
        accent = {"⃗": r"\vec", "̂": r"\hat", "̇": r"\dot", "̃": r"\tilde"}.get(
            prop("chr", ""), r"\overline"
        )
        return accent + "{" + part("e") + "}"
    return "".join(latex(c) for c in el)


def marks(run):
    result = []
    for attr, kind in (
        ("bold", "bold"),
        ("italic", "italic"),
        ("underline", "underline"),
        ("strike", "strike"),
        ("superscript", "superscript"),
        ("subscript", "subscript"),
    ):
        if getattr(run.font, attr):
            result.append({"type": kind})
    fmt = {}
    if run.font.size:
        fmt["fontSize"] = (
            f"{run.font.size.pt * 4 / 3:.2f}".rstrip("0").rstrip(".") + "px"
        )
    fonts = word_attr(run._r, "rPr/rFonts", "eastAsia") or run.font.name
    if fonts and re.fullmatch(r"[\w .-]{1,80}", fonts):
        fmt["fontFamily"] = fonts
    if run.font.color.rgb is not None:
        fmt["color"] = "#" + str(run.font.color.rgb)
    if fmt:
        result.append({"type": "textStyle", "attrs": fmt})
    bg = word_attr(run._r, "rPr/shd", "fill")
    if re.fullmatch("[a-fA-F0-9]{6}", bg):
        result.append({"type": "highlight", "attrs": {"color": "#" + bg}})
    elif word_attr(run._r, "rPr/highlight") not in ("", "none"):
        result.append({"type": "highlight", "attrs": {"color": "#ffff00"}})
    return result


def text(value, styles=()):
    return {
        "type": "text",
        "text": value,
        **({"marks": list(styles)} if styles else {}),
    }


class WordStory:
    def __init__(self, source):
        self.source = source
        self.image_bytes = 0
        self.numbering = {}
        # Resolve paragraph style numbering as well as direct list properties.
        try:
            root = source.part.numbering_part.element
        except (KeyError, NotImplementedError):
            # Word documents without lists may omit the optional numbering part.
            return
        abstracts = {
            n.get(qn("w:abstractNumId")): n for n in root.findall(qn("w:abstractNum"))
        }
        for num in root.findall(qn("w:num")):
            abstract = abstracts.get(word_attr(num, "abstractNumId"))
            if abstract is None:
                continue
            for lvl in abstract.findall(qn("w:lvl")):
                level = lvl.get(qn("w:ilvl"), "0")
                start = word_attr(lvl, "start", default="1")
                for ov in num.findall(qn("w:lvlOverride")):
                    if ov.get(qn("w:ilvl")) == level:
                        start = word_attr(ov, "startOverride", default=start)
                self.numbering[num.get(qn("w:numId")), level] = (
                    "bulletList"
                    if word_attr(lvl, "numFmt") == "bullet"
                    else "orderedList",
                    int(start) if start.isdigit() else 1,
                )

    def picture(self, drawing):
        meta = next((x for x in drawing.iter() if local(x) == "docPr"), None)
        alt = (meta.get("descr") or meta.get("name") or "") if meta is not None else ""
        link = next(
            (
                x.get(qn("r:embed")) or x.get(qn("r:id"))
                for x in drawing.iter()
                if local(x) in ("blip", "imagedata")
            ),
            None,
        )
        part = self.source.part.related_parts.get(link)
        if part and part.content_type.startswith("image/"):
            raw = part.blob
            self.image_bytes += len(raw)
            if self.image_bytes > 48 * 1024**2:
                raise ValueError("DOCX image limit exceeded")
            try:
                with Image.open(BytesIO(raw)) as img:
                    if img.width * img.height > 32_000_000:
                        raise ValueError("DOCX pixel limit exceeded")
                    if img.format not in {"PNG", "JPEG", "GIF", "WEBP"}:
                        buf = BytesIO()
                        img.convert("RGBA").save(buf, format="PNG")
                        mime, raw = "image/png", buf.getvalue()
                    else:
                        mime = Image.MIME[img.format]
                        img.verify()
                a = {
                    "src": "data:" + mime + ";base64," + b64encode(raw).decode(),
                    "alt": alt,
                }
                ext = next((x for x in drawing.iter() if local(x) == "extent"), None)
                if ext is not None and ext.get("cx", "").isdigit():
                    a["width"] = max(1, min(16000, round(int(ext.get("cx")) / 9525)))
                return {"type": "image", "attrs": a}
            except (OSError, SyntaxError, KeyError, Image.DecompressionBombError):
                pass
        return {
            "type": "paragraph",
            "content": [text("[DOCX · " + (alt or "image") + " · ⚠]")],
        }

    def paragraph(self, p):
        style = (p.style.name or "").lower() if p.style else ""
        heading = re.search(r"(?:heading|标题)\s*([1-6])", style)
        level = int(heading[1]) if heading else (1 if style in ("title", "标题") else 0)
        attrs = {"level": level} if level else {}
        align = word_attr(p._p, "pPr/jc")
        if align in ("left", "center", "right", "both"):
            attrs["textAlign"] = "justify" if align == "both" else align
        fmt = p.paragraph_format
        for key, value in (
            ("spaceBefore", fmt.space_before),
            ("spaceAfter", fmt.space_after),
            ("firstIndent", fmt.first_line_indent),
            ("leftIndent", fmt.left_indent),
        ):
            if value is not None:
                attrs[key] = round(value.pt, 1)
        if fmt.line_spacing is not None:
            sp = fmt.line_spacing
            attrs["leading"] = f"{sp.pt:g}pt" if hasattr(sp, "pt") else f"{sp:g}"
        if fmt.widow_control is not None:
            attrs["guardLines"] = fmt.widow_control
        if fmt.keep_with_next:
            attrs["keepNext"] = True
        if fmt.keep_together:
            attrs["keepLines"] = True
        nodes, inline = [], []

        def flush():
            if inline:
                nodes.append(
                    {
                        "type": "heading" if level else "paragraph",
                        **({"attrs": dict(attrs)} if attrs else {}),
                        "content": inline[:],
                    }
                )
                inline.clear()

        def walk(el, style_marks=()):
            tag = local(el)
            if tag in (
                "del",
                "moveFrom",
                "rPr",
                "pPr",
                "fallback",
                "Fallback",
                "instrText",
                "sdtPr",
            ):
                return
            if tag == "r":
                style_marks = [*style_marks, *marks(Run(el, p))]
            elif tag == "hyperlink":
                ref = self.source.part.rels.get(el.get(qn("r:id")))
                if (
                    ref
                    and ref.is_external
                    and re.match(r"^(?:https?://|mailto:)", ref.target_ref, re.I)
                ):
                    style_marks = [
                        *style_marks,
                        {"type": "link", "attrs": {"href": ref.target_ref}},
                    ]
            elif tag in ("drawing", "pict", "object"):
                flush()
                image = self.picture(el)
                if image["type"] == "image" and attrs.get("textAlign"):
                    image["attrs"]["textAlign"] = attrs["textAlign"]
                nodes.append(image)
                return
            elif tag in ("oMath", "oMathPara"):
                for obj in [el] if tag == "oMath" else el.findall(qn("m:oMath")):
                    eq = latex(obj).strip()
                    if not eq:
                        inline.append(text("[DOCX · formula · ⚠]"))
                    elif tag == "oMathPara":
                        flush()
                        nodes.append({"type": "blockMath", "attrs": {"latex": eq}})
                    else:
                        inline.append({"type": "inlineMath", "attrs": {"latex": eq}})
                return
            elif tag == "br" and el.get(qn("w:type")) == "column":
                flush()
                attrs["breakBefore"] = "column"
                return
            elif tag == "br" and el.get(qn("w:type")) == "page":
                flush()
                nodes.append({"type": "pageBreak"})
                return
            elif tag in ("br", "cr"):
                inline.append({"type": "hardBreak"})
            elif tag in ("t", "tab", "noBreakHyphen"):
                value = {"tab": "\t", "noBreakHyphen": "‑"}.get(tag, el.text or "")
                if value:
                    inline.append(text(value, style_marks))
            else:
                if tag == "sym":
                    inline.append(text("[DOCX · symbol · ⚠]"))
            for child in el:
                walk(child, style_marks)

        if fmt.page_break_before:
            nodes.append({"type": "pageBreak"})
        walk(p._p)
        flush()
        return nodes or [{"type": "paragraph", **({"attrs":attrs} if attrs else {})}]

    def blocks(self, parts):
        out, stack = [], []
        for part in parts:
            if isinstance(part, Table):
                out.append(self.table(part))
                stack = []
                continue
            nodes = self.paragraph(part)
            fmt = (
                part._p
                if part._p.find(qn("w:pPr") + "/" + qn("w:numPr")) is not None
                else getattr(part.style, "element", None)
            )
            num = word_attr(fmt, "pPr/numPr/numId")
            ilvl = word_attr(fmt, "pPr/numPr/ilvl", default="0")
            if not num or num == "0" or nodes[0]["type"] != "paragraph":
                stack = []
                out.extend(nodes)
                continue
            kind, start = self.numbering.get(
                (num, ilvl), self.numbering.get((num, "0"), ("orderedList", 1))
            )
            depth = min(int(ilvl) if ilvl.isdigit() else 0, len(stack), 8)
            stack = stack[: depth + 1]
            if len(stack) == depth or stack[depth][0] != (num, kind):
                stack = stack[:depth]
                parent = out if depth == 0 else stack[-1][1]["content"][-1]["content"]
                entry = {"type": kind, "content": []}
                if kind == "orderedList" and 0 <= start <= 1000000:
                    entry["attrs"] = {"start": start}
                parent.append(entry)
                stack.append(((num, kind), entry))
            stack[-1][1]["content"].append({"type": "listItem", "content": nodes})
        return out

    def table(self, t):
        rows, above = [], {}
        for tr in t._tbl.tr_lst:
            cells, next_above = [], {}
            header = tr.find(qn("w:trPr") + "/" + qn("w:tblHeader")) is not None
            col = 0
            for tc in tr.tc_lst:
                span = min(max(tc.grid_span, 1), 512)
                if tc.vMerge == "continue" and col in above:
                    node = above[col]
                    node["attrs"]["rowspan"] += 1
                else:
                    node = {
                        "type": "tableHeader" if header else "tableCell",
                        "attrs": {"colspan": span, "rowspan": 1},
                        "content": self.blocks(_Cell(tc, t).iter_inner_content())
                        or [{"type": "paragraph"}],
                    }
                    fill = word_attr(tc, "tcPr/shd", "fill")
                    if re.fullmatch("[a-fA-F0-9]{6}", fill):
                        node["attrs"]["cellFill"] = "#" + fill
                    cells.append(node)
                next_above[col] = node
                col += span
            rows.append({"type": "tableRow", "content": cells})
            above = next_above
        return {"type": "table", "content": rows}


def import_word(path, title):
    with ZipFile(path) as archive:
        if (
            len(archive.infolist()) > 4096
            or sum(x.file_size for x in archive.infolist()) > 96 * 1024**2
        ):
            raise ValueError("DOCX expanded size limit exceeded")
    source = Document(path)
    story = WordStory(source)

    def main_flow():
        def walk(container):
            for child in container:
                tag = local(child)
                if tag == "p":
                    yield Paragraph(child, source)
                elif tag == "tbl":
                    yield Table(child, source)
                elif tag in ("sdt", "sdtContent", "customXml", "ins", "moveTo"):
                    yield from walk(child)

        yield from walk(source.element.body)

    from ..formatting.word import word_sections
    content = word_sections(source,story,main_flow())
    if not content or not any(
        n.get("content") or n.get("type") in ("image", "blockMath") for n in content
    ):
        raise ValueError("No supported Word content")
    settings = {}
    if source.sections:
        s = source.sections[0]
        for section in source.sections:
            if word_attr(section._sectPr,"cols","num") == "2":
                space=word_attr(section._sectPr,"cols","space")
                if space.isdigit() and int(space)<=2268:
                    settings["column_gap_mm"]=min(40,round(int(space)*25.4/1440,2))
                break
        if s.page_height and s.page_width:
            short, long = sorted((s.page_height.cm, s.page_width.cm))
            settings["orientation"] = (
                "landscape" if s.page_width > s.page_height else "portrait"
            )
            settings["page_size"] = (
                "a3" if long > 36 else "letter" if short > 21.3 and long < 29 else "a4"
            )
        if s.left_margin:
            settings["margin_preset"] = (
                "narrow"
                if s.left_margin.cm < 1.9
                else "wide"
                if s.left_margin.cm > 3
                else "normal"
            )
        if word_attr(s._sectPr, "cols", "num") == "2":
            settings["columns"] = 2
        for area, field in ((s.header, "header_text"), (s.footer, "footer_text")):
            if area.is_linked_to_previous:
                continue
            strings = []
            for p in area.paragraphs:
                if any(
                    re.search(r"\bPAGE\b", x.text or "", re.I)
                    for x in p._p.iter(qn("w:instrText"))
                ):
                    settings["show_page_number"] = True
                elif p.text.strip():
                    strings.append(p.text.strip())
            settings[field] = " ".join(strings)[:500]
    heading = next((n for n in content if n["type"] == "heading"), {})
    name = "".join(child.get("text", "") for child in heading.get("content", []))
    return rebuild_document_from_content_json(
        BoardDocument(title=title or name or path.stem, page_settings=settings),
        {"type": "doc", "content": content},
    )
