"""Bridge account-discovered models that are newer than Pi's bundled catalog."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from openclass_core.services.codex_app_server import codex_home_path, list_codex_models


def _pi_input_modalities(modalities: object) -> list[str]:
    # The installed Pi text adapter accepts only these two catalog values.
    if not isinstance(modalities, list):
        return []
    return [kind for kind in ("text", "image") if kind in modalities]


@lru_cache(maxsize=8)
def _bundled_chat_models(catalog_path: str, modified_at: int) -> dict[str, dict]:
    del modified_at
    catalog = json.loads(Path(catalog_path).read_text(encoding="utf-8"))
    # Pi 1.7 keys entries by type:id. Earlier catalogs used the bare model ID.
    return {
        entry.get("id") or key.removeprefix("chat:"): entry
        for group in catalog.values() for key, entry in group.items()
        if entry.get("type", "chat") == "chat" and not key.startswith(("image:", "classifier:"))
    }


def ensure_pi_codex_model(
    *, binary: str, agent_dir: Path, owner_user_id: str, model: str,
    connection_id: str | None = None,
) -> None:
    from openclass_core.services.pi_agent_runtime import _pi_auth_lock, _read_json_object, _write_private_text

    executable = Path(binary).resolve()
    for parent in executable.parents:
        catalog = parent / "node_modules/@earendil-works/pi-ai/dist/providers/data/openai-codex.json"
        if catalog.is_file():
            bundled = _bundled_chat_models(str(catalog), catalog.stat().st_mtime_ns).get(model)
            break
    else:
        return  # This adapter overlays the inspected npm distribution's catalog.
    with _pi_auth_lock(agent_dir):
        path = agent_dir / "models.json"
        config = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"providers": {}}
        providers = config.setdefault("providers", {})
        provider = providers.setdefault("openai-codex", {})
        models = provider.setdefault("models", [])
        repaired = False
        for item in models:
            if "input" in item:
                inputs = _pi_input_modalities(item["input"])
                if inputs != item["input"]:
                    item["input"] = inputs
                    repaired = True
        registered = next((item for item in models if item.get("id") == model), None)
        # A persisted models[] entry shadows the entire SDK definition. Pi uses
        # 16,384 when its cap is missing, including for models shipped with a larger one.
        if registered is not None and bundled is not None and "maxTokens" not in registered:
            cap = bundled.get("maxTokens")
            if type(cap) is int and cap > 0:
                registered["maxTokens"] = cap
                repaired = True
        if registered is not None or bundled is not None:
            if repaired:
                _write_private_text(path, json.dumps(config, indent=2) + "\n")
            if registered is not None and "text" not in registered.get("input", ["text"]):
                raise RuntimeError(f"The selected Codex model does not accept text input: {model}")
            return
        discovered = next((item for item in list_codex_models(owner_user_id, connection_id)
                           if item.get("model") == model and item.get("hidden") is not True), None)
        if discovered is None:
            raise RuntimeError(f"The selected Codex model is unavailable for this ChatGPT account: {model}")
        # Only read metadata fields. Cached model prompts never enter Pi configuration.
        cached = _read_json_object(codex_home_path(owner_user_id, connection_id) / "models_cache.json")
        metadata = next((item for item in cached.get("models", [])
                         if isinstance(item, dict) and item.get("slug") == model), {})
        modalities = discovered.get("inputModalities")
        if modalities is None:
            modalities = metadata.get("input_modalities", ["text", "image"])
        inputs = _pi_input_modalities(modalities)
        if "text" not in inputs:
            raise RuntimeError(f"The selected Codex model does not accept text input: {model}")
        efforts = {item.get("reasoningEffort") for item in discovered.get("supportedReasoningEfforts", [])
                   if isinstance(item, dict)}
        definition = {
            "id": model,
            "name": discovered.get("displayName") or model,
            "input": inputs,
            "reasoning": bool(efforts),
            "thinkingLevelMap": {
                level: ("none" if level == "off" else level) if (
                    "none" if level == "off" else level
                ) in efforts else None
                for level in ("off", "minimal", "low", "medium", "high", "xhigh", "max")
            },
        }
        context_window = metadata.get("context_window")
        if isinstance(context_window, int) and not isinstance(context_window, bool) and context_window > 0:
            definition["contextWindow"] = context_window
        # Inherit Pi's existing Codex API and OAuth provider. Pi supplies its
        # conservative defaults for limits absent from the account metadata.
        models.append(definition)
        _write_private_text(path, json.dumps(config, indent=2) + "\n")
