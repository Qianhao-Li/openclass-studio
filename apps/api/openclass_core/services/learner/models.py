from __future__ import annotations

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from openclass_core.models import AIModelSelection

Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
GoalTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
Passage = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)]
Result = Literal["correct", "partial", "incorrect", "pending", "void"]
Mode = Literal["choice", "written", "recall"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class MaterialRef(Input):
    lesson_id: Identifier
    key: Identifier
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class GoalInput(Input):
    request_id: UUID
    lesson_id: Identifier
    title: GoalTitle
    material: MaterialRef | None = None


class CheckInput(Input):
    request_id: UUID
    lesson_id: Identifier | None = None
    goal_id: Identifier
    mode: Mode = "choice"
    use_material: bool = True
    text_model: AIModelSelection | None = None
    language: str = Field(default="en", min_length=2, max_length=64)


class CheckContent(Input):
    question: Passage
    choices: list[GoalTitle] = Field(default_factory=list, max_length=6)
    correct_index: int | None = Field(default=None, ge=0, le=5)
    reference: Passage
    hint: str = Field(default="", max_length=2000)
    feedback: Passage

    @model_validator(mode="after")
    def check_choices(self):
        if self.choices:
            if not 2 <= len(self.choices) or len({x.casefold() for x in self.choices}) != len(
                self.choices
            ):
                raise ValueError("Each choice must be distinct.")
            if self.correct_index is None or self.correct_index >= len(self.choices):
                raise ValueError("The answer must name one available choice.")
        elif self.correct_index is not None:
            raise ValueError("A written question cannot have a choice key.")
        return self


class AnswerInput(Input):
    answer: Passage


class Grading(Input):
    result: Literal["correct", "partial", "incorrect", "pending"]
    feedback: Passage
    certain: bool


class Correction(Input):
    expected_version: int = Field(ge=1)
    result: Literal["correct", "partial", "incorrect", "void"]
    reason: str = Field(min_length=1, max_length=1200)


class PlanInput(Input):
    request_id: UUID
    title: GoalTitle
    goals: list[Identifier] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def unique_goals(self):
        if len(set(self.goals)) != len(self.goals):
            raise ValueError("Select each goal only once.")
        return self


class Search(Input):
    query: str = Field(min_length=1, max_length=300)
    since: date | None = None
    until: date | None = None
    include_courses: bool = False
    course_offset: int = Field(default=0, ge=0)
    semantic: bool = True

    @model_validator(mode="after")
    def check_dates(self):
        if self.since and self.until and self.until < self.since:
            raise ValueError("End date must follow start date.")
        return self


class Preferences(Input):
    personalize: bool = True
    daily_limit: int = Field(default=10, ge=1, le=50)
    teaching_preference: str = Field(default="", max_length=500)
    timezone: str = Field(default="UTC", min_length=1, max_length=100)
    expected_version: int = Field(default=0, ge=0)
