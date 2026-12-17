"""Small, transient router hints. The server verifies ownership, consent and source text."""

from typing import Literal

from pydantic import BaseModel, Field


class LearningFact(BaseModel):
    kind: Literal["preference", "background", "goal", "difficulty", "budget"]
    timing: Literal["unspecified", "this_week", "next_weekday", "date", "turn_only", "uncertain"] = (
        "unspecified"
    )
    weekday: int | None = Field(default=None, ge=1, le=7)
    until_date: str = Field(default="", max_length=10)
    minutes: int | None = Field(default=None, ge=1, le=1440)
    quote: str = Field(min_length=1, max_length=180)
    topic: str = Field(default="", max_length=80)
    facet: Literal[
        "example",
        "pace",
        "depth",
        "language",
        "format",
        "practice",
        "sequence",
        "other",
    ] = "other"


class LearningSignal(BaseModel):
    example_request: bool = False
    practice: bool = False
    focus: str = Field(default="", max_length=80)
    discipline: str = Field(default="", max_length=56)
    discipline_translations: list[str] = Field(default_factory=list, max_length=2)
    equivalents: list[str] = Field(default_factory=list, max_length=3)
    skip: bool = False
    private: bool = False
    facts: list[LearningFact] = Field(default_factory=list, max_length=4)
