"""Render a scoped presentation plan in local Studio and retain its complete resource graph."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import subprocess

from ..staged_board_assets import current_staged_board_assets
from .assets import artifact_bytes, parse_artifact
from .components import ComponentArtifact, ComponentSpec
from .component_view import component_page
from .content_review import check_cancelled
from .generation import plan_visual, generate_visual
from .presentation_drafting import CAPABILITIES, render_component
from .presentation_intent import directives, resolve_directives, section_level, ordinal
from .presentation_reflection import context_for, reflect_presentations
from .runtime import ROOT

_RUNTIME = ROOT / ".cache/interactive-visuals/components"


@dataclass
class LocalPresentationTurn:
    owner: str
    lesson: str
    request: object
    goals: list = field(default_factory=list)


_LOCAL: ContextVar[LocalPresentationTurn | None] = ContextVar("local_board_presentations", default=None)


def bind_local_presentations(function):
    @wraps(function)
    def process(lesson_id, request, *, user_id, **kwargs):
        if _LOCAL.get() is not None:
            return function(lesson_id, request, user_id=user_id, **kwargs)
        token = _LOCAL.set(LocalPresentationTurn(user_id, lesson_id, request))
        try:
            return function(lesson_id, request, user_id=user_id, **kwargs)
        finally:
            _LOCAL.reset(token)

    return process


def prepare_writer_outline(adapter, brief, *, owner, on_activity, is_cancelled):
    from .presentation_planning import plan_outline, writer_outline

    turn = _LOCAL.get()
    if (
        not turn
        or turn.owner != owner
        or not adapter
        or turn.request.board_visual_mode == "on_request"
        or brief.get("output_preference") == "single_sentence"
        or not _enabled()
    ):
        return ""
    rules = directives(turn.request.message)
    policy = resolve_directives("proactive", rules)
    if not policy.permitted or policy.plain_document:
        return ""
    inputs = {**brief, "display_constraints": rules.model_dump(mode="json") if rules else {}}
    turn.goals = plan_outline(
        adapter, inputs, lesson_id=turn.lesson, on_activity=on_activity, is_cancelled=is_cancelled
    )
    return writer_outline(turn.goals)


def prepare_task_outline(adapter, task, focus, *, on_activity, is_cancelled):
    from .presentation_planning import task_brief

    turn = _LOCAL.get()
    if not turn or task.requested_action not in {"write", "edit"}:
        return ""
    return prepare_writer_outline(
        adapter,
        task_brief(task, focus),
        owner=turn.owner,
        on_activity=on_activity,
        is_cancelled=is_cancelled,
    )


def _enabled():
    return os.getenv("OPENCLASS_BOARD_GENUI_ENABLED", "true").lower() in {"1", "true", "yes"}


def reflect_local_write(
    document,
    *,
    owner,
    adapter,
    lesson_id,
    on_activity,
    is_cancelled,
    original=None,
    authorized_span=None,
):
    turn = _LOCAL.get()
    if not turn or turn.owner != owner:
        return document
    return add_presentations(
        document,
        None,
        turn.request,
        owner=owner,
        adapter=adapter,
        lesson_id=lesson_id,
        on_activity=on_activity,
        is_cancelled=is_cancelled,
        original=original,
        authorized_span=authorized_span,
    )


def add_initial_presentations(document, requirement, request, **inputs):
    if request.board_visual_mode == "on_request":
        from .local_concept_authoring import add_frozen_illustration

        return add_frozen_illustration(document, requirement, request, **inputs)
    return add_presentations(document, requirement, request, **inputs)


def store_view(stage, resources, artifact):
    raw = artifact_bytes(artifact)
    digest = hashlib.sha256(raw).hexdigest()
    payload = {digest: raw}
    if isinstance(artifact, ComponentArtifact):
        payload.update({h: resources[h] for h in artifact.dependencies.values()})
    stage.figure_payloads[digest] = payload
    return digest


def local_runtime(stage, adapter):
    resources = {}

    def build(_owner, spec):
        path = (
            Path(__file__).parent / "static/concept-document.js"
            if spec.engine == "mcp-app"
            else _RUNTIME / (spec.engine + ".js")
        )
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        resources[digest] = data
        dependencies = {"script": digest}
        if spec.engine in {"activity", "json-render"}:
            style = path.with_suffix(".css").read_bytes()
            dependencies["style"] = hashlib.sha256(style).hexdigest()
            resources[dependencies["style"]] = style
        return ComponentArtifact(spec=spec, dependencies=dependencies)

    def validate(value, _activity, _cancel):
        if value["engine"] not in {"echarts", "mermaid", "markmap", "activity", "json-render"}:
            raise ValueError("The local renderer was not selected")
        return ComponentSpec.model_validate(value)

    def inspect(_owner, artifact, cancelled):
        check_cancelled(cancelled)
        def resource(digest):
            return resources[digest] if digest in resources else stage.archive.assets[digest]
        html = component_page(artifact, resource)
        env = {
            k: v
            for k, v in os.environ.items()
            if k in {"PATH", "HOME", "TMPDIR", "SYSTEMROOT", "PLAYWRIGHT_BROWSERS_PATH", "OPENCLASS_TEST_CHROME_CHANNEL"}
        }
        rendered = subprocess.run(
            [
                "node",
                str(ROOT / "scripts/board-component-preview.mjs"),
                "--readout",
                "--presentation-images"
                if getattr(adapter, "supports_source_visual_tools", False)
                else "--presentation",
            ],
            cwd=ROOT,
            input=html,
            text=True,
            capture_output=True,
            timeout=30,
            env=env,
        )
        if rendered.returncode:
            raise ValueError("The local presentation did not render")
        return json.loads(rendered.stdout)

    return resources, build, validate, inspect


def add_presentations(
    document,
    requirement,
    request,
    *,
    owner,
    lesson_id,
    adapter,
    on_activity,
    is_cancelled,
    original=None,
    authorized_span=None,
):
    stage = current_staged_board_assets()
    mode = request.board_visual_mode or "proactive"
    policy = resolve_directives(mode, directives(request.message))
    if (
        not stage
        or stage.owner_user_id != owner
        or not adapter
        or mode != "proactive"
        or not policy.permitted
        or policy.plain_document
        or requirement
        and requirement.output_preference == "single_sentence"
        or not _enabled()
    ):
        return document
    resources, build, validate, inspect = local_runtime(stage, adapter)

    def describe(node):
        digest = node.get("attrs", {}).get("artifactHash", "")
        raw = stage.archive.assets.get(digest) if getattr(stage, "archive", None) else None
        if raw:
            artifact = parse_artifact(raw, digest)
            from .presentation_reflection import describe_representation

            rendered = None
            if getattr(artifact.spec, "engine", None) in {"openui", "activity", "parameter", "json-render"}:
                try:
                    rendered = inspect(owner, artifact, is_cancelled)
                except (KeyError, RuntimeError, ValueError, TimeoutError, subprocess.TimeoutExpired):
                    check_cancelled(is_cancelled)
            return describe_representation(artifact, rendered=rendered)
        return {"title": node.get("attrs", {}).get("title", "")}

    capabilities = {k: v for k, v in CAPABILITIES.items() if k != "openui"}
    if os.getenv("OPENCLASS_INTERACTIVE_VISUALS_ENABLED", "true").lower() not in {"1", "true", "yes"}:
        capabilities.pop("experiment")

    from . import composition_author as oc
    if not oc.enabled():
        capabilities.pop(oc.ENGINE, None)

    def allowed(section, labels, choice):
        if choice in {"text", "existing"}:
            return True
        local = policy.for_section(section)
        media = {"chart", "interactive"} if choice in {"json-render", "experiment", "calculator", "quiz"} else {"chart"}
        return local.allows_section(section) and local.permits_fragment(labels, media)

    def permit_result(plan, draft, payload):
        labels = [
            draft.title,
            draft.description,
            plan.observation,
            json.dumps(payload, ensure_ascii=False),
        ]
        kind = (
            "experiment"
            if isinstance(payload, dict) and payload.get("view") == "switch"
            else plan.choice
        )
        return allowed(context.section_by_anchor[plan.anchor], labels, kind)

    def render(plan, evidence):
        if plan.choice == "experiment":
            from .presentation_interaction import interaction_instruction, summarize_gestures
            measurements = {}
            instruction = interaction_instruction(plan)
            excerpt = json.dumps(evidence, ensure_ascii=False)
            spec = plan_visual(
                adapter,
                instruction=instruction,
                excerpt=excerpt,
                images=[],
                on_activity=on_activity,
                is_cancelled=is_cancelled,
            )
            artifact = generate_visual(
                adapter,
                spec=spec,
                interaction_evidence=measurements,
                excerpt=excerpt,
                images=[],
                instruction=instruction,
                on_activity=on_activity,
                is_cancelled=is_cancelled,
            )
            proof = {
                "title": spec.title,
                "description": spec.description,
                "kind": spec.kind,
                "controls": [{"id": c.id, "label": c.label, "observable": c.observable} for c in spec.controls],
                "interactions": summarize_gestures(measurements),
                "browser_verified": True,
            }
        else:
            artifact, proof = render_component(
                plan,
                evidence,
                owner=owner,
                adapter=adapter,
                build=build,
                inspect=inspect,
                validate=validate,
                on_activity=on_activity,
                is_cancelled=is_cancelled,
                permit_result=permit_result,
            )
        check_cancelled(is_cancelled)
        digest = store_view(stage, resources, artifact)
        identity = (
            "reflection_"
            + hashlib.sha256((document.id + str(plan.anchor) + digest).encode()).hexdigest()[:24]
        )
        return {
            "type": "interactiveVisualBlock",
            "attrs": {
                "componentId": identity,
                "artifactHash": digest,
                "title": artifact.spec.title,
                "height": 360,
            },
        }, proof

    context = context_for(
        document,
        original.content_json.get("content", []) if original else [],
        section_level,
        ordinal,
        describe,
        new_board=original is None,
        authorized_span=authorized_span,
    )
    return reflect_presentations(
        document,
        context=context,
        capabilities=capabilities,
        allowed=allowed,
        render=render,
        adapter=adapter,
        owner=owner,
        lesson_id=lesson_id,
        outline=_LOCAL.get().goals if _LOCAL.get() else [],
        on_activity=on_activity,
        is_cancelled=is_cancelled,
    )
