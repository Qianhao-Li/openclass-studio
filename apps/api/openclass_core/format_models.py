"""Bounded, data-only editor operations. No CSS, DOM selectors, asset IDs or callbacks."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class FormatStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: Literal[
        "all",
        "body",
        "heading",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "image",
        "table",
        "tableHeader",
        "tableCell",
        "blockquote",
        "list",
        "codeBlock",
        "blockMath",
        "citationReference",
    ] = "all"
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)
    row: int | None = Field(default=None, ge=0)
    column: int | None = Field(default=None, ge=0)
    text: str = Field(default="", max_length=1000)
    property: str = Field(min_length=1, max_length=48)
    value: str = Field(max_length=512)


class FormatPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    steps: list[FormatStep] = Field(min_length=1, max_length=128)


class StyleTemplate(FormatPlan):
    name: str = Field(min_length=1, max_length=60, pattern=r"^[^\x00-\x1f]+$")
