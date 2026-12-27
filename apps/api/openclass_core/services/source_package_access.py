"""Authorize a Sources view without materializing every course in the account."""
from typing import NamedTuple

from fastapi import HTTPException

from openclass_core.models import CoursePackage
from openclass_core.services import workspace_state


class SourcePackage(NamedTuple):
    id: str
    title: str


def require_source_package(user_id: str, package_id: str) -> CoursePackage | SourcePackage:
    # Repository and in-flight RIDOC scopes retain their existing access adapter.
    if (workspace_state.current_repository_workspace_scope() is not None
            or workspace_state.current_ridoc_turn_workspace_scope() is not None):
        return workspace_state.get_package(workspace_state.load_workspace_for_user(user_id), package_id)
    mode = workspace_state.course_store_mode()
    if mode in {"ridoc_required", "ridoc_new_only"}:
        store = workspace_state.get_ridoc_workspace_store()
        if store._existing_index(user_id, package_id) is not None:
            # The owner-scoped index selects the package; the authoritative
            # archive still validates its revision and integrity before access.
            package = store.load_archive(user_id, package_id=package_id).package
            return SourcePackage(package.id, package.title)
        if mode == "ridoc_required":
            raise HTTPException(status_code=404, detail=f"Unknown course package {package_id}")
        return workspace_state.get_package(workspace_state.get_store().load_for_user(user_id), package_id)
    return workspace_state.get_package(workspace_state.load_workspace_for_user(user_id), package_id)
