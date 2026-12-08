"""Use the selected interactive model's limits for each call, within the enclosing turn."""

from contextlib import contextmanager
import os
import time

from openclass_core.services.ai_call_budget import AICallBudget, bind_ai_call_budget, current_ai_call_budget


@contextmanager
def interactive_model_call(adapter):
    default = 1200 if getattr(adapter, "reasoning_effort", None) in {"max", "ultra"} else 600
    seconds = int(os.environ.get("OPENCLASS_INTERACTIVE_MODEL_TIMEOUT_SECONDS", default))
    if not 30 <= seconds <= 1800:
        raise ValueError("Interactive model timeout must be between 30 and 1800 seconds")
    parent = current_ai_call_budget()
    deadline = time.monotonic() + seconds
    budget = AICallBudget(
        deadline_monotonic=min(deadline, parent.deadline_monotonic) if parent else deadline,
        max_output_tokens=min(65536, parent.max_output_tokens) if parent else 65536,
        max_output_chars=min(320000, parent.max_output_chars) if parent else 320000,
    )
    with bind_ai_call_budget(budget):
        budget.checkpoint()
        yield budget
