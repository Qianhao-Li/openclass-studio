"""Stateless style preview. Only the existing revision-bound save path can persist a change."""

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from openclass_core.models import BoardDocument
from openclass_core.format_models import FormatStep, FormatPlan, StyleTemplate
from .operations import apply_plan
from .templates import validate_template
from .layout import inspect_layout, repair


class FormatPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document: BoardDocument
    action: Literal[
        "inspect",
        "repair",
        "saveTemplate",
        "applyTemplate",
        "deleteTemplate",
        "importTemplate",
        "apply",
    ]
    name: str = Field(default="", max_length=60)
    template: StyleTemplate | None = None
    plan: FormatPlan | None = None


def preview(request: FormatPreview):
    doc = request.document.model_copy(deep=True)
    action = request.action
    if action in ("inspect", "repair"):
        issues = inspect_layout(doc, measure=True)
        if action == "repair":
            repair(doc, range(len(doc.content_json.get("content", []))), issues)
            issues = inspect_layout(doc, measure=True)
        return {
            "content": doc.content_json,
            "settings": doc.page_settings,
            "issues": issues,
        }
    if action == "importTemplate" and request.template:
        library = {t.name: t for t in doc.page_settings.style_templates}
        tpl = validate_template(request.template)
        if tpl.name in library or len(library) >= 16:
            raise ValueError("Duplicate or full style library")
        doc.page_settings.style_templates.append(tpl)
    else:
        plan = (
            request.plan
            if action == "apply"
            else FormatPlan(steps=[FormatStep(property=action, value=request.name)])
        )
        if not plan:
            raise ValueError("Missing plan")
        doc = apply_plan(doc, plan)
    return {"content": doc.content_json, "settings": doc.page_settings, "issues": []}
