"""Preserve localized field names when passing course records to the OpenUI parser."""

import json
import re

# A delimiter followed by an identifier and a colon introduces a record field.
# Match literals first so their contents, including embedded programs, stay intact.
_LITERAL = r""""(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\x60(?:\\.|[^\x60\\])*\x60"""
_COMMENT = r"//[^\r\n]*|/\*[\s\S]*?\*/"
_TRIVIA = r"(?:\s|//[^\r\n]*(?:\r\n|\r|\n|\Z)|/\*[\s\S]*?\*/)*"
_FIELD = re.compile(
    _LITERAL + "|" + _COMMENT
    + r"|(?P<prefix>[{,]" + _TRIVIA + r")(?P<key>[^\W\d]\w*)(?=\s*:)"
)


def quote_record_keys(program: str) -> str:
    if program.isascii():
        return program

    def quoted(match):
        name = match["key"]
        if name is None or name.isascii():
            return match[0]
        return match["prefix"] + json.dumps(name, ensure_ascii=False)

    return _FIELD.sub(quoted, program)
