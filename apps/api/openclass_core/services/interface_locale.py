"""Learner interface language for model-authored conversation text."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Literal

InterfaceLocale = Literal["en", "zh-CN", "fr"]
INTERFACE_LOCALE_HEADER = "X-OpenClass-Locale"

_LANGUAGE_NAMES: dict[str, str] = {
    "en": "English",
    "zh-CN": "Simplified Chinese",
    "fr": "French",
}
_current_locale: ContextVar[InterfaceLocale | None] = ContextVar("openclass_interface_locale", default=None)


def normalize_interface_locale(value: str | None) -> InterfaceLocale | None:
    """Accept only resolved locales; unknown or missing values carry no preference."""
    candidate = (value or "").strip()
    return candidate if candidate in _LANGUAGE_NAMES else None  # type: ignore[return-value]


@contextmanager
def interface_locale_context(value: str | None) -> Iterator[None]:
    token = _current_locale.set(normalize_interface_locale(value))
    try:
        yield
    finally:
        _current_locale.reset(token)


def current_interface_locale() -> InterfaceLocale | None:
    return _current_locale.get()


def with_reply_language(system_prompt: str) -> str:
    """Append the conversation language rule when the request carried an interface locale."""
    locale = current_interface_locale()
    if locale is None:
        return system_prompt
    language = _LANGUAGE_NAMES[locale]
    return (
        f"{system_prompt}\n\n"
        "Conversation language: write learner-facing text in the language of the learner's latest message. "
        f"When that message gives no clear language signal, or when you start without learner text, use {language}, "
        "the learner's interface language. Keep quoted source content, titles, code, and formulas in their original language."
    )
