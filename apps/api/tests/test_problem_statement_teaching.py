import json

import pytest

from openclass_core.services.chat.prompts.board_roles import BOARD_ROLE, TEACHER_ROLE
from openclass_core.services.ai_execution_adapter import PI_BOARD_GENERATION_INSTRUCTIONS, STRUCTURED_BOARD_GENERATION_INSTRUCTIONS
from openclass_core.services.existing_board.explanation_workflow import CHATBOT_APPROVED_DIRECTIVE_INSTRUCTIONS
from openclass_core.services.interactive_visuals.presentation_intent import resolve
from openclass_core.services.original_source_delivery import _all_strings


def test_question_on_board_reasons_in_chat():
    assert BOARD_ROLE in PI_BOARD_GENERATION_INSTRUCTIONS
    assert BOARD_ROLE in STRUCTURED_BOARD_GENERATION_INSTRUCTIONS
    assert TEACHER_ROLE in CHATBOT_APPROVED_DIRECTIVE_INSTRUCTIONS


@pytest.mark.parametrize("message, allowed", [
    ("这一轮只用文字、数学公式和表格，暂不画图。", False),
    ("Use only text, formulas and tables.", False),
    ("本次只用文字、结构公式和表格。", False),
    ("Utilise uniquement du texte, des formules et des tableaux.", False),
    ("Utilise uniquement du texte pour la légende. Ajoute un graphique.", True),
    ("第二节只用文字、化学公式和表格，第一节要画图。", True),
    ("第一节只用文字和公式，第二节画图。", True),
    ("引用「这一轮只用文字、公式和表格」这个句子，再展示地图。", True),
    ("Use plain text for the glossary. Plot the speed.", True),
])
def test_displays(message, allowed):
    policy = resolve("proactive", message)
    assert policy.permitted == allowed
    if not allowed:
        assert policy.allows_medium([], {"table"}) and not policy.plain_document


def test_continuation_preserves_escaped_text():
    text = 'a\n"b"'
    prompt = json.dumps({"evidence": [{"expanded_text":text}]})
    assert text in list(_all_strings(prompt + "\n\nPrevious response:\nnotes"))
    assert text not in list(_all_strings(prompt[:-1] + "\n\nPrevious response:\nnotes"))
