"""Verified current-turn attachments at the existing board source boundary."""
import base64
import hashlib
from contextlib import contextmanager
from contextvars import ContextVar
from openclass_core.models import SourceQueryRef, SourceQueryScope
from openclass_core.services.chat_attachments import SUPPORTED_CHAT_IMAGE_MIME_TYPES, prepare_chat_attachments, verify_chat_attachments
from openclass_core.services.codex_app_server import CodexAppServerError
from openclass_core.services.google_sources.board_context import request_source_scope
from openclass_core.services.source_content_contract import SourceRoleContext
_attachments = ContextVar('teaching_current_attachments', default=None)

def prepare_teaching_attachments(request, *, user_id, package_id, board_empty=False, board_write_opt_out=False):
    if not request.attachments:
        return (request, None)
    verified = verify_chat_attachments(owner_user_id=user_id, package_id=package_id, attachments=request.attachments)
    expected_hashes = {item.source.id: str(item.source.metadata.get('content_hash') or '').lower() for item in verified}
    for item in verified:
        _verify_attachment_hash(item.path, expected_hashes[item.source.id])
    prepared = prepare_chat_attachments(attachments=verified)
    image_index = 0
    for item in verified:
        expected_hash = expected_hashes[item.source.id]
        _verify_attachment_hash(item.path, expected_hash)
        mime = item.source.mime_type.split(';', 1)[0].strip().lower()
        if mime in SUPPORTED_CHAT_IMAGE_MIME_TYPES:
            raw = base64.b64decode(prepared.image_inputs[image_index].partition(',')[2], validate=True)
            if hashlib.sha256(raw).hexdigest() != expected_hash:
                raise CodexAppServerError('The prepared attachment does not match its original hash. Add it again.')
            image_index += 1
    scope = request_source_scope(request)
    refs = [SourceQueryRef(source_ingestion_id=item.source.id, source_content_hash=expected_hashes[item.source.id]) for item in verified if board_empty or not item.source.mime_type.startswith('image/')]
    if refs and scope is None:
        request = request.model_copy(update={'source_query_scope': SourceQueryScope(mode='source' if len(refs) == 1 else 'sources', refs=refs)})
    elif refs and scope is not None:
        # An explicit attachment and a selected page range are both current-turn inputs.
        # A repeated file never widens a restricted selection to the entire file.
        known = {ref.source_ingestion_id for ref in scope.refs}
        extra = [ref for ref in refs if ref.source_ingestion_id not in known]
        if extra:
            if scope.mode in {"source", "sources"}:
                combined = SourceQueryScope(mode="sources", refs=[*scope.refs, *extra])
            elif not scope.refs:
                raise ValueError("Choose the source files or pages to combine with attachments.")
            else:
                combined = SourceQueryScope(mode="references", refs=[*scope.refs, *extra])
            request = request.model_copy(update={"source_query_scope": combined})
    from openclass_core.services.original_attachment_delivery import original_attachment_batch
    batch = original_attachment_batch(verified, prepared, owner_user_id=user_id, package_id=package_id)
    return (request, SourceRoleContext(prepared.prompt_context, image_inputs=prepared.image_inputs, image_manifest=batch.image_manifest if batch is not None else [], original_delivery=batch))

@contextmanager
def bind_teaching_attachments(context):
    token = _attachments.set(context)
    try:
        yield
    finally:
        _attachments.reset(token)

def current_image_context():
    """Only images verified and bound by prepare_teaching_attachments qualify."""
    context = _attachments.get()
    if context is not None and context.image_inputs and context.original_delivery is not None:
        return context
    return None


def current_image_question(request, decision, *, user_id, package_id):
    """Keep an independent image question out of the board task planner."""
    from openclass_core.services.turn_intent import (
        has_explicit_board_interaction_request, has_explicit_board_location_cue,
        has_explicit_document_mutation_request,
    )
    if (not request.attachments or not decision or decision.board_input_basis != "attachment"
            or decision.intent != "learning_need" or decision.learning_flow != "teach" or decision.explicit_teaching_request
            or decision.relation_to_active in {"continue", "supplement"}
            or request.interaction_mode != "ask" or request.board_generation_action or request.teaching_action
            or request.board_task_confirmation or request.selection or request.selections
            or request.formula_ink or request.source_query_scope):
        return None
    context = current_image_context()
    if context is None or len(context.image_inputs) != len({a.source_ingestion_id for a in request.attachments}):
        return None
    message = request.message
    if (has_explicit_document_mutation_request(message)
            or has_explicit_board_location_cue(message) or has_explicit_board_interaction_request(message)):
        return None
    from openclass_core.services import source_retrieval_policy as policy
    store = policy.source_evidence_store
    sources = (store.list_sources(owner_user_id=user_id, package_id=package_id)
               if policy.auto_source_retrieval_enabled(user_id, store.path) else [])
    if policy.mentions_separate_material(message, sources):
        return None
    context.original_delivery.validate_current()
    return context


def with_turn_attachments(context):
    attachment = _attachments.get()
    if attachment is None:
        return context
    from openclass_core.services.original_source_delivery import OriginalSourceBatch, combine_original_batches
    first, second = (getattr(context, 'original_delivery', None), getattr(attachment, 'original_delivery', None))
    batches = [item for item in (first, second) if item is not None]
    if any((not isinstance(item, OriginalSourceBatch) for item in batches)):
        from openclass_core.services.original_delivery_group import OriginalDeliveryGroup
        combined = OriginalDeliveryGroup(batches)
        return SourceRoleContext('Authorized original source and attachment identities await bounded delivery.', original_delivery=combined)
    combined = combine_original_batches(batches) if batches else None
    images = combined.model_image_inputs if combined is not None else []
    if combined is None and (getattr(context, 'image_inputs', []) or attachment.image_inputs):
        raise ValueError('An attachment image cannot be delivered without its original input contract.')
    return SourceRoleContext('\n\n'.join((str(part) for part in (context, attachment) if part)), image_inputs=images, image_manifest=combined.image_manifest if combined else [], original_delivery=combined)

def _verify_attachment_hash(path, expected_hash):
    if len(expected_hash) != 64 or any((char not in '0123456789abcdef' for char in expected_hash)):
        raise CodexAppServerError('The attachment has no verifiable original hash. Add it again.')
    with path.open('rb') as original:
        actual_hash = hashlib.file_digest(original, 'sha256').hexdigest()
    if actual_hash != expected_hash:
        raise CodexAppServerError('The attachment original changed and no longer matches its hash. Add it again.')
