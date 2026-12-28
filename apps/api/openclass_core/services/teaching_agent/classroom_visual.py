"""Use Studio's existing staged archive and model for the current classroom only."""

import os
import subprocess

from openclass_core.services.interactive_visuals import composition_author as oc
from openclass_core.services.interactive_visuals import local_presentation as local
from openclass_core.services.interactive_visuals.presentation_intent import resolve
from openclass_core.services.rich_document import document_to_markdown
from openclass_core.services.staged_board_assets import current_staged_board_assets
from . import visual_tools as tools
from .checkpoints import digest


def _stage(work):
    context = work.turn.context
    stage = current_staged_board_assets()
    if not stage or stage.owner_user_id != context.owner_user_id:
        raise ValueError("This visual requires the current lesson's staged resources.")
    return stage


def policy_for(work):
    if not local._enabled() or not oc.enabled():
        return None
    policy = resolve(work.request.board_visual_mode or "proactive", work.request.message)
    return policy if policy.permitted and not policy.plain_document else None


def experiments_available(work):
    return os.getenv("OPENCLASS_INTERACTIVE_VISUALS_ENABLED", "true").lower() in {
        "1",
        "true",
        "yes",
    } and bool(work.sources.adapter)


def offer_visual(work):
    if policy_for(work) and current_staged_board_assets():
        enabled = experiments_available(work)
        tools.offer(
            work, tools.ComposeOrModel if enabled else tools.Compose, experiments=enabled, native=False
        )


def load_spec(work, key):
    stage = _stage(work)
    raw = stage.figure_payloads.get(key, {}).get(key) or stage.archive.assets[key]
    return local.parse_artifact(raw, key).spec


def compose(work, fig, payload):
    owner = work.turn.context.owner_user_id
    stage = _stage(work)
    resources, build, validate, inspect = local.local_runtime(stage, work.sources.adapter)
    spec = validate({**fig.model_dump(exclude={"payload_json"}), "payload": payload}, None, work.cancelled)
    artifact = build(owner, spec)
    oc.check_observations(spec.payload, inspect(owner, artifact, work.cancelled))
    work.guard()
    return local.store_view(stage, resources, artifact)


def experiment(work, fig, markdown):
    stage = _stage(work)
    work.sources.check()
    options = dict(
        instruction=fig.missing_behavior + "\n" + fig.rules,
        excerpt=document_to_markdown(work.document) + "\n" + markdown,
        images=[],
        on_activity=work.activity,
        is_cancelled=work.cancelled,
    )
    spec = local.plan_visual(work.sources.adapter, **options)
    visual = local.generate_visual(work.sources.adapter, spec=spec, **options)
    work.guard()
    return local.store_view(stage, {}, visual)


def insert(work, data, fragment, blocks, pos):
    if not policy_for(work):
        return "Visual authoring is disabled."
    try:
        key = tools.checked(work, data.figure, blocks, pos, markdown=data.markdown)
    except (ValueError, OSError, RuntimeError, subprocess.TimeoutExpired, RecursionError) as exc:
        return tools.issue(exc)
    identity = digest([work.turn.context.lesson_id, work.request.turn_id, len(work.calls), key])[:26]
    fragment.content_json["content"].append(
        {
            "type": "interactiveVisualBlock",
            "attrs": dict(
                componentId="visual_" + identity, artifactHash=key, title=data.figure.title, height=320
            ),
        }
    )
