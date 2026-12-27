from fastapi import APIRouter, Depends, Request, Response

from openclass_core.services import history_feedback as local
from openclass_core.studio_dependencies import current_user


def private(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/api/workbench/v1/lessons/{lesson}/history/feedback", dependencies=[Depends(private)])


@router.get("")
def summary(request: Request, lesson: str, user=Depends(current_user)):
    return local.summary(request.app.state.studio_state, user.id, lesson)


@router.get("/{node}")
def comments(request: Request, lesson: str, node: str, user=Depends(current_user)):
    return local.feedback(request.app.state.studio_state, user.id, lesson, node)


@router.post("/{node}")
def comment(request: Request, lesson: str, node: str, data: local.Comment, user=Depends(current_user)):
    return local.feedback(request.app.state.studio_state, user.id, lesson, node, data)


@router.put("/{node}")
def vote(request: Request, lesson: str, node: str, data: local.Vote, user=Depends(current_user)):
    return local.feedback(request.app.state.studio_state, user.id, lesson, node, data)
