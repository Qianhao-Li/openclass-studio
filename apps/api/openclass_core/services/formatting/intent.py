"""Routing hint only. The task manager decides intent, authorization and scope."""

import re

_ACTION = re.compile(
    r"^(?:请你?|麻烦|帮我|直接|给我|再|现在|能否请你)*\s*(?:在(?:当前|本|这)(?:页|文档|板书|讲义)|把|将|让|用|为|给|对|修改|调整|更改|改成|换成|设为|设置|应用|套用|统一|排版|加粗|取消|清除|优化|修复|自动|检查并|全文|正文|标题|选中|这段)|^(?:please\s+)?(?:set|format|style|apply|change|make|align|bold|italicize|highlight|adjust|use|fix|reformat)\b",
    re.I,
)
_STYLE = re.compile(
    r"字号|字体|行距|缩进|字重|字形|边距|栏距|栏间|[双两单分]栏|通栏|跨栏|加粗|粗体|斜体|下划线|删除线|上标|下标|居中|对齐|加下划线|[调改]为.{0,3}[红绿蓝黄白紫]色|分节|[左右]缩进|[左中右]对齐|[项编]目符号|编号|版式|格式刷|行高|[有无]序列表|行内|上标|下标|底色|颜色|高亮|段前|段后|样式|排版|格式|页眉|页脚|页码|水印|纸张|分页|横向|纵向|模板|[黑宋楷仿]体|[磅号]字|字色|背景|行号|[0-9]\s*(?:pt|px)|\b(?:styles?|font|spacing|margins?|columns?|highlight|bold|italic|underline|align|center|format|layout|template|print|heading|paragraph|header|footer|watermark|spacing|indent|color|page numbers?)\b",
    re.I,
)
_NEG = re.compile(
    r"不要|别改|不用|无需|禁止|如何|怎么|为什么|怎样|[?？]|\b(?:don't|never|do not|how to|without changing)\b",
    re.I,
)


def formatting_request(message: str) -> bool:
    text = re.sub(r'[「“].*?[”」]|`[^`]*`|"[^"]*"', " ", message or "").strip()
    if _NEG.search(text):
        return False
    return bool(_ACTION.search(text) and _STYLE.search(text))


def has_layout_terms(text):
    return bool(
        re.search(
            r"字号|字体|缩进|行距|页边距|单栏|双栏|两栏|分栏|通栏|跨栏|黑体|宋体|楷体|字色|页眉|页脚|水印|排版|\b(?:font|columns?|margins?|landscape|portrait|typeface|point size|line spacing)\b",
            text,
            re.I,
        )
    )


def bind_request(draft, request, refs, opt_out):
    typed = grounded_style_request(request.message, draft.format_request)
    draft = draft.model_copy(update={"format_request": typed})
    if opt_out or draft.action not in ("write", "edit") or not typed:
        if draft.format_only and not opt_out and draft.action == "edit":
            # A non-verbatim directive cannot fall back to rewriting the content.
            return draft.model_copy(
                update={
                    "format_request": "",
                    "format_only": False,
                    "action": "unresolved",
                    "missing_items": ["action"],
                }
            )
        return draft.model_copy(update={"format_request": "", "format_only": False})
    if draft.format_only:
        if (
            draft.action != "edit"
            or draft.destination != "current_lesson"
            or getattr(draft, "value_changes", [])
        ):
            return draft.model_copy(
                update={
                    "action": "unresolved",
                    "missing_items": ["action"],
                    "format_only": False,
                }
            )
        if refs and draft.extent == "whole_board":
            return draft.model_copy(
                update={"extent": "paragraph", "location_kind": "target_range"}
            )
    return draft


def current_format_request(message, decision):
    """Classify the turn only. The task and confirmation stages still own authorization."""
    if decision.board_write_opt_out:
        return False
    quote = decision.document_format_quote.strip()
    return bool(quote and quote in message) or formatting_request(message)


def grounded_style_request(message: str, quote: str) -> str:
    """Match separate literal sentences in order. Never accept substituted settings."""
    text = quote.strip()
    if not text or len(text) > 4000:
        return ""
    if text in message:
        return text
    # Do not split decimal point sizes, names, or comma-separated constraints.
    parts = [
        part.strip()
        for part in re.split(r"(?<=[。；;！？!?])|(?<=\.)\s+|[\r\n]+", text)
        if part.strip()
    ]
    if len(parts) < 2 or len(parts) > 64:
        return ""
    offset = 0
    for part in parts:
        start = message.find(part, offset)
        if start < 0:
            return ""
        offset = start + len(part)
    verified = "\n".join(parts)
    return verified if len(verified) <= 4000 else ""


def freeze_appearance(outcome, turn, message, retry):
    """Only supplement an existing requirement, never change readiness or grant a write."""
    if (
        retry
        or outcome.requirement is None
        or getattr(turn, "board_write_opt_out", False)
    ):
        return outcome
    req = outcome.requirement
    quote = grounded_style_request(message, getattr(turn, "document_format_quote", ""))
    if not req.format_request and quote:
        req = req.model_copy(update={"format_request": quote})
    if not req.format_request:
        return outcome
    plan = outcome.teaching_plan
    if outcome.ready_for_board:
        plan = (
            (plan or "")
            + "\n"
            + (
                "The document editor applies typography and layout after writing. Use actual Markdown "
                "heading levels (#, ##, ###) for all declared headings in order. Each named section "
                "must have its own heading and content. Never simulate columns with tables, spaces, "
                "bold paragraphs, or HTML. Use tables only for tabular data. Do not print formatting "
                "instructions as prose. Frozen appearance requirements: "
                + req.format_request
            )
        )
    return outcome.model_copy(update={"requirement": req, "teaching_plan": plan})
