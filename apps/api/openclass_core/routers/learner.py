"""Account-owned practice and review. The authenticated principal supplies the owner."""

from openclass_core.services.learner.classroom import QuizHint, QuizSubmission, board_quiz, reveal_board_hint
from openclass_core.services.learner.continuity import default_review_here
from fastapi import APIRouter, Depends, Response

from openclass_core.studio_dependencies import current_user
from openclass_core.services.learner import memory_store, memory_read, memory_history, memory_lifecycle
from fastapi import Query
from pydantic import BaseModel,Field
from typing import Literal
from openclass_core.services.learner import skills,memory_media,deadlines,work_regions
from openclass_core.services.learner import assessment, materials, records, review
from openclass_core.services.learner.models import (
    AnswerInput,
    CheckInput,
    Correction,
    GoalInput,
    PlanInput,
    Preferences,
    Search,
)
from openclass_core.services.learner.planner import ReviewRequest, suggest
from openclass_core.services.learner.search import search


def private(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/api/learner", dependencies=[Depends(private)])


@router.get("/memory")
def memory_dashboard(lesson_id: str | None = None, user=Depends(current_user)):
    return memory_read.dashboard(user.id, lesson_id)


@router.get("/memory/history")
def memory_history_preview(lesson_id: str, offset: int = Query(0,ge=0,le=10000), user=Depends(current_user)):
    return memory_history.batch(user.id, lesson_id,offset)[2]


@router.post("/memory/history")
def import_memory(request: memory_history.SelectedHistory, user=Depends(current_user)):
    return memory_history.extract(user.id,request)


@router.put("/memory/settings")
def configure_memory(request: memory_store.Settings, user=Depends(current_user)):
    return memory_store.update_settings(user.id, request)


@router.post("/memory/notes")
def add_memory(request: memory_store.NoteInput, user=Depends(current_user)):
    return memory_store.change(user.id, None, request)


@router.put("/memory/notes/{key}")
def edit_memory(key: str, request: memory_store.NoteInput, user=Depends(current_user)):
    return memory_store.change(user.id, key, request)


@router.delete("/memory/notes/{key}")
def delete_memory(key: str, version: int, user=Depends(current_user)):
    return memory_store.change(user.id, key, version=version)


@router.post("/memory/notes/{key}/undo")
def undo_memory(key: str, version: int, user=Depends(current_user)):
    return memory_lifecycle.restore(user.id,key,version)


@router.post("/memory/suggestions/{key}/decision")
def decide_memory(key: str, request:memory_lifecycle.Decision, user=Depends(current_user)):
    return memory_lifecycle.decide(user.id,key,request)


@router.post("/memory/deadlines/{key}")
def decide_deadline(key: str, request: deadlines.Decision, user=Depends(current_user)):
    return deadlines.decide(user.id,key,request)


@router.get("/memory/images")
def list_memory_images(lesson_id:str,user=Depends(current_user)):
    return memory_media.images(user.id,lesson_id)


@router.get("/memory/images/{source_id}")
def preview_memory_image(lesson_id:str,source_id:str,user=Depends(current_user)):
    return memory_media.preview(user.id,lesson_id,source_id)


@router.post("/memory/media-purpose")
def change_image_purpose(body:memory_media.Purpose,user=Depends(current_user)):
    return work_regions.reclassify(user.id,body)


@router.post("/memory/media/read")
def read_memory_step(body:memory_media.Area,user=Depends(current_user)):
    return memory_media.read(user.id,body)


@router.post("/memory/media-grants")
def review_memory_step(body:memory_media.Confirm,user=Depends(current_user)):
    return memory_media.review(user.id,body)


@router.delete("/memory/media-grants/{key}")
def revoke_memory_step(key:str,user=Depends(current_user)):
    return memory_media.revoke(user.id,key)


class SkillLink(BaseModel):
    criterion:Literal["whole","concept","interpretation","units","direction","calculation","diagnose"]="whole"
    skill:str=Field(default="",max_length=120)
    family:str=Field(default="",max_length=120)
    version:int=Field(ge=1)
    fingerprint:str=Field(min_length=64,max_length=64)


@router.get("/memory/skills")
def skill_list(user=Depends(current_user)):
    return skills.overview(user.id)


@router.put("/memory/skills/{check}")
def map_skill(check:str, body:SkillLink,user=Depends(current_user)):
    return skills.approve(user.id,check,**body.model_dump())


@router.get("/overview")
def overview(lesson_id: str | None = None, user=Depends(current_user)):
    return records.overview(user.id, lesson_id)


@router.get("/lessons/{lesson_id}/materials")
def lesson_materials(lesson_id: str, user=Depends(current_user)):
    return [item.summary() for item in materials.materials(user.id, lesson_id)]


@router.post("/goals")
def create_goal(request: GoalInput, timezone: str | None = None, user=Depends(current_user)):
    return records.add_goal(user.id, request, timezone)


@router.get("/goals/{goal_id}")
def goal_detail(goal_id: str, user=Depends(current_user)):
    return records.detail(user.id, goal_id)


@router.delete("/goals/{goal_id}")
def forget_goal(goal_id: str, user=Depends(current_user)):
    return records.forget(user.id, goal_id)


@router.post("/checks")
def create_check(request: CheckInput, user=Depends(current_user)):
    return assessment.generate(user.id, request)


@router.post("/checks/{check_id}/hint")
def show_hint(check_id: str, user=Depends(current_user)):
    return assessment.hint(user.id, check_id)


@router.delete("/checks/{check_id}")
def forget_check(check_id: str, user=Depends(current_user)):
    return records.forget_check(user.id, check_id)


@router.post("/checks/{check_id}/answers")
def submit_answer(check_id: str, request: AnswerInput, user=Depends(current_user)):
    return assessment.submit(user.id, check_id, request.answer)


@router.put("/checks/{check_id}/assessment")
def correct_answer(check_id: str, request: Correction, user=Depends(current_user)):
    return assessment.correct(user.id, check_id, request)


@router.post("/search")
def search_history(request: Search, user=Depends(current_user)):
    return search(user.id, request)


@router.post("/review-courses")
def create_review_course(request: PlanInput, user=Depends(current_user)):
    return review.start(user.id, request)


@router.post("/review-suggestions")
def suggest_review_goals(request: ReviewRequest, user=Depends(current_user)):
    return suggest(user.id, request)


@router.put("/preferences")
def save_preferences(request: Preferences, user=Depends(current_user)):
    return records.set_preferences(user.id, request)

@router.post("/lessons/{lesson_id}/quiz-answers")
def save_classroom_quiz(lesson_id: str, request: QuizSubmission, user=Depends(current_user)):
    return board_quiz(user.id, lesson_id, request)


@router.post("/lessons/{lesson_id}/review-here")
def use_previous_practice(lesson_id: str, user=Depends(current_user)):
    return default_review_here(user.id, lesson_id)

@router.post("/lessons/{lesson_id}/quiz-hints")
def save_classroom_hint(lesson_id: str, request: QuizHint, user=Depends(current_user)):
    return reveal_board_hint(user.id, lesson_id, request)
