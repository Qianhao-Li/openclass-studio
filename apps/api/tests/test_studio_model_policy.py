import pytest
from openclass_core.models import AIModelCatalog, AIModelOption, AIModelSelection
from openclass_core.services.studio_personal_models import resolve_personal_model_selection


def catalog():
    return AIModelCatalog(text=[AIModelOption(provider="deepseek", model="test-personal-model", access_method="personal_api",
        label="Personal model", capability="text", enabled=True, configured=True)],
        defaults={"text": AIModelSelection(provider="deepseek", model="test-personal-model", access_method="personal_api")})


def test_personal_model_selection_never_falls_back_to_platform_credits():
    personal = AIModelSelection(provider="deepseek", model="test-personal-model", access_method="personal_api")
    assert resolve_personal_model_selection(personal, user_id="local_one", catalog_builder=lambda _:catalog()) == personal
    with pytest.raises(RuntimeError, match="unavailable"):
        resolve_personal_model_selection(personal.model_copy(update={"access_method":"platform_credits"}),
            user_id="local_one", catalog_builder=lambda _:catalog())


def test_unavailable_explicit_model_is_preserved_as_an_error():
    chosen = AIModelSelection(provider="deepseek", model="missing-personal-model", access_method="personal_api")
    with pytest.raises(RuntimeError, match="unavailable"):
        resolve_personal_model_selection(chosen, user_id="local_one", catalog_builder=lambda _:catalog())


def test_astra_is_selected_only_on_supported_accounts(monkeypatch):
    from openclass_core.services import codex_app_server, codex_connections, pi_agent_runtime, studio_personal_models as policy
    monkeypatch.setattr(policy, 'pi_runtime_available', lambda: True)
    monkeypatch.setattr(policy, 'pi_api_provider_catalog', lambda: ())
    monkeypatch.setattr(codex_connections, 'resolve_codex_lease', lambda *_: None)
    monkeypatch.setattr(pi_agent_runtime, 'pi_credentials_available', lambda **_: True)
    available = [{'model': 'account-default', 'isDefault': True}, {'model': 'gpt-6.3-astra',
                  'defaultReasoningEffort': 'medium', 'supportedReasoningEfforts': [{'reasoningEffort': 'medium'}]}]
    monkeypatch.setattr(codex_app_server, 'list_codex_models', lambda owner, connection_id: available)
    active = policy.personal_model_catalog('owner', 'account-a')
    selected = active.defaults['text']
    assert (selected.model, selected.connection_id, selected.reasoning_effort) == ('gpt-6.3-astra', 'account-a', 'medium')
    assert [item.model for item in active.text if item.default] == ['gpt-6.3-astra']
    manual = selected.model_copy(update={'model': 'account-default'})
    assert resolve_personal_model_selection(manual, user_id='owner') == manual
    available[1]['hidden'] = True
    other = policy.personal_model_catalog('owner', 'account-b')
    assert other.defaults['text'].model == 'account-default'
    assert all(item.model != 'gpt-6.3-astra' for item in other.text)
    with pytest.raises(RuntimeError, match='unavailable'):
        resolve_personal_model_selection(selected, user_id='owner')


def test_studio_pi_loads_astra_for_personal_key_and_subscription(monkeypatch, tmp_path):
    import json
    from openclass_core.services import pi_codex_model_catalog, pi_provider_catalog, pi_agent_runtime
    installed = pi_provider_catalog.pi_api_provider('openai')
    assert any(model['model'] == 'gpt-6.3-astra' for model in installed['models'])
    monkeypatch.setattr(pi_codex_model_catalog, 'codex_home_path', lambda *_: tmp_path)
    monkeypatch.setattr(pi_codex_model_catalog, 'list_codex_models', lambda *_: [
        {'model': 'gpt-6.3-astra', 'displayName': 'GPT 6.3 Astra', 'supportedReasoningEfforts': [{'reasoningEffort': 'medium'}]}
    ])
    for provider in ('openai', 'openai_codex'):
        for _ in range(2):
            pi_provider_catalog.ensure_pi_text_model(
                binary=pi_agent_runtime.pi_binary_path(), agent_dir=tmp_path, owner_user_id='owner',
                model='gpt-6.3-astra', provider=provider, connection_id='account-a' if provider == 'openai_codex' else None,
            )
        profile = json.loads((tmp_path / 'models.json').read_text())['providers'][provider.replace('_', '-')]
        assert 'baseUrl' not in profile and 'apiKey' not in profile
        assert [row['id'] for row in profile['models']] == ['gpt-6.3-astra']


@pytest.mark.parametrize(("scenario", "attempts"), [
    ("recover", 2), ("persistent", 2), ("partial", 1), ("cancelled", 1), ("credentials", 1),
])
def test_pi_retries_a_tls_reset_once_only_before_output(monkeypatch, tmp_path, scenario, attempts):
    from openclass_core.services import pi_agent_runtime as runtime

    client = runtime.PiTextClient(owner_user_id="local", provider="test", model="offline",
        access_method="personal_api", binary="unused", runtime_root=tmp_path)
    reset = "fetch failed: Client network socket disconnected before secure TLS connection was established (ECONNRESET)"
    calls, text, events = [], [], []

    def attempt(**kwargs):
        calls.append(kwargs["request_id"])
        if kwargs["is_cancelled"]():
            raise RuntimeError("Pi request cancelled")
        if scenario == "credentials":
            raise RuntimeError("API key unavailable")
        if scenario == "partial":
            kwargs["on_text_delta"]("First sentence")
        if len(calls) == 1 or scenario == "persistent":
            raise RuntimeError(reset)
        return "Saved answer"

    monkeypatch.setattr(client, "_run_once", attempt)
    monkeypatch.setattr(runtime.ai_usage_logger, "log_event", lambda *args, **kwargs: None)

    def run():
        return client.complete_text(system_prompt="Test", user_prompt="Question",
            on_text_delta=text.append, on_activity=events.append, is_cancelled=lambda: scenario == "cancelled")

    if scenario == "recover":
        assert run().output_text == "Saved answer"
    else:
        with pytest.raises(RuntimeError, match={"cancelled": "cancelled", "credentials": "API key"}.get(scenario, "ECONNRESET")):
            run()
    assert len(calls) == len(set(calls)) == attempts
    assert text == (["First sentence"] if scenario == "partial" else [])
    assert [event.metadata["kind"] for event in events] == ["model_retry"] * (attempts - 1)
