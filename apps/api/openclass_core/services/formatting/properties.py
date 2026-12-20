"""Single source of supported keys and units for structured AI and template commands."""

import math
import re

PAGE = {
    "margin_preset": "normal|narrow|wide",
    "page_size": "a4|letter|a3",
    "orientation": "portrait|landscape",
    "columns": "1|2",
    "column_gap_mm": "mm 0..40",
    "page_border": "boolean",
    "background_style": "plain|warm|grid",
    "watermark_text": "text",
    "header_text": "text",
    "footer_text": "text",
    "show_page_number": "boolean",
    "line_numbers": "boolean",
}
MARKS = {
    key: "boolean"
    for key in ("bold", "italic", "underline", "strike", "superscript", "subscript")
}
TEXT = {
    **MARKS,
    "fontFamily": "font name",
    "fontSize": "px or pt",
    "color": "#RRGGBB",
    "highlight": "#RRGGBB",
    "clearFormatting": "true",
}
PARA = {
    "leading": "line multiplier 0.5..6 or 6pt..120pt",
    "firstIndent": "pt -120..300",
    "leftIndent": "pt 0..300",
    "spaceBefore": "pt 0..300",
    "spaceAfter": "pt 0..300",
    "keepNext": "boolean",
    "keepLines": "boolean",
    "textAlign": "left|center|right|justify",
}
FLOW = {
    "sectionColumns": "1|2 (start here, until next section)",
    "spanColumns": "boolean",
    "breakBefore": "column|page",
    "guardLines": "boolean",
}
OBJECT = {
    "cellFill": "#RRGGBB",
    "width": "image px 16..4000",
    "wrap": "boolean",
    "headingLevel": "0 for body or 1..6",
    "listType": "bulletList|orderedList|blockquote|paragraph",
    "numberHeadings": "boolean",
    "columnWidth": "table column px 25..1000",
}
ACTIONS = {
    "copyFormat": "source block index (number)",
    "saveTemplate": "name",
    "applyTemplate": "name",
    "deleteTemplate": "name",
    "repairLayout": "true",
}
CATALOG = {**PAGE, **TEXT, **PARA, **FLOW, **OBJECT, **ACTIONS}
FONTS = {
    "宋体": "Songti SC,SimSun,serif",
    "黑体": "Heiti SC,SimHei,sans-serif",
    "楷体": "Kaiti SC,KaiTi,serif",
    "仿宋": "STFangsong,FangSong,serif",
    "微软雅黑": "Microsoft YaHei,PingFang SC,sans-serif",
}


def number(value, low, high):
    v = float(value)
    if not math.isfinite(v) or not low <= v <= high:
        raise ValueError("Number outside supported range")
    return int(v) if v.is_integer() else v


def parsed(key, raw):
    if key not in CATALOG:
        raise ValueError("Unknown style property")
    v = raw.strip()
    spec = CATALOG[key]
    if (
        v == "reset"
        and key not in ACTIONS
        and key not in ("headingLevel", "listType", "numberHeadings", "clearFormatting")
    ):
        return None
    if key == "copyFormat" and v.isdecimal():
        return int(v)
    if spec in ("boolean", "true"):
        if v.lower() not in (["true"] if spec == "true" else ["true", "false"]):
            raise ValueError("Expected a boolean")
        return v.lower() == "true"
    if key in ("columns", "sectionColumns", "headingLevel"):
        if v not in (list("0123456") if key == "headingLevel" else ["1", "2"]):
            raise ValueError("Invalid count")
        return int(v)
    if "|" in spec and v in spec.split("|"):
        return v
    if spec in ("name", "text") and not re.search(r"[\x00-\x1f]", raw):
        if spec == "text" or 0 < len(v) <= 60:
            return v
    if key == "fontFamily" and re.fullmatch(r"""[\w ."',-]{1,180}""", v):
        return FONTS.get(v, v)
    if spec == "#RRGGBB" and re.fullmatch(r"#[a-fA-F0-9]{6}", v):
        return v
    if key == "column_gap_mm":
        return number(v.removesuffix("mm"), 0, 40)
    if key in ("width", "columnWidth"):
        return round(
            number(
                v.removesuffix("px"),
                16 if key == "width" else 25,
                4000 if key == "width" else 1000,
            )
        )
    if key == "fontSize":
        px = float(v[:-2]) * 4 / 3 if v.endswith("pt") else float(v.removesuffix("px"))
        return f"{number(round(px, 2), 1, 300)}px"
    if key == "leading":
        return (
            f"{number(v[:-2], 6, 120)}pt"
            if v.endswith("pt")
            else str(number(v, 0.5, 6))
        )
    if spec.startswith("pt "):
        return number(v.removesuffix("pt"), -120 if key == "firstIndent" else 0, 300)
    raise ValueError(f"Unsupported value for {key}")
