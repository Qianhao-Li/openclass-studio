"""Owner-scoped lesson reads. A control operation must not open lesson bodies."""
from fastapi import HTTPException

from openclass_core.models import WorkspaceState
from openclass_core.services import workspace_state as state


def _missing(lesson_id):
    raise HTTPException(status_code=404, detail=f"Unknown lesson {lesson_id}")


def _bound(user_id):
    turn = state.current_ridoc_turn_workspace_scope()
    if turn is not None:
        if turn.owner_user_id != user_id:
            raise HTTPException(403, "RIDOC owner access required")
        return turn.workspace
    scope = state._repository_scope_for_user(user_id)
    return scope.workspace_override if scope else None


def _native_id(user_id: str, lesson_id: str) -> str | None:
    scope = state.current_repository_workspace_scope()
    if scope is not None:
        if not state.is_ridoc_lesson_for_user(user_id, lesson_id):
            # A missing lesson in a native repository cannot fall through to a personal store.
            if state.course_store_mode() == "ridoc_required":
                _missing(lesson_id)
            return None
    elif state.course_store_mode() == "legacy":
        return None
    store = state.get_ridoc_workspace_store()
    package_id = store.package_id_for_lesson(user_id, lesson_id)
    if not package_id and (scope is not None or state.course_store_mode() == "ridoc_required"):
        _missing(lesson_id)
    return package_id


def _compat(user_id):
    if state.current_repository_workspace_scope() is None and state.course_store_mode() == "ridoc_new_only":
        return state.get_store().load_for_user(user_id)
    return state.load_workspace_for_user(user_id)


def authorize_lesson(user_id: str, lesson_id: str) -> str | None:
    """Resolve only the current actor's package. Legacy calls have no native ID."""
    bound = _bound(user_id)
    if bound is None:
        package_id = _native_id(user_id, lesson_id)
        if package_id is not None:
            return package_id
        state.find_lesson_package(_compat(user_id), lesson_id)
        return None
    package, _ = state.find_lesson_package(bound, lesson_id)
    return package.id if getattr(package, "storage_kind", None) == "ridoc" else None


def lesson_workspace(user_id: str, lesson_id: str) -> WorkspaceState:
    """A response/read projection. Never use this as an account-wide write snapshot."""
    bound = _bound(user_id)
    if bound is not None:
        state.find_lesson_package(bound, lesson_id)
        return bound.model_copy(deep=True)
    scope = state._repository_scope_for_user(user_id)
    if scope is not None:
        # Preserve repository package aliases and the version used by later CAS.
        workspace = state._repository_workspace(scope)
        state.find_lesson_package(workspace, lesson_id)
        return workspace
    package_id = _native_id(user_id, lesson_id)
    if package_id is None:
        return _compat(user_id)
    package = state.get_ridoc_workspace_store().load_package(user_id, package_id=package_id)
    workspace = WorkspaceState(packages=[package], active_package_id=package.id)
    state.find_lesson_package(workspace, lesson_id)
    return workspace


def selected_lesson(user_id: str, lesson_id: str):
    """Return a private editable lesson without cloning the rest of a staged turn."""
    bound = _bound(user_id)
    if bound is not None:
        return state.find_lesson_package(bound, lesson_id)[1].model_copy(deep=True)
    if state.current_repository_workspace_scope() is not None:
        return state.find_lesson_package(lesson_workspace(user_id, lesson_id), lesson_id)[1]
    package_id = _native_id(user_id, lesson_id)
    if package_id is None:
        return state.find_lesson_package(_compat(user_id), lesson_id)[1]
    package = state.get_ridoc_workspace_store().load_package(
        user_id, package_id=package_id, only_lesson_id=lesson_id,
    )
    return state.get_lesson(package, lesson_id)
