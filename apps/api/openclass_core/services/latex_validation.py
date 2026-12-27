"""Validate authored math with the same locked KaTeX runtime as the editor."""
from __future__ import annotations
import json
import shutil
import subprocess
from threading import Lock
from typing import Any
from openclass_core.models import BoardDocument
from openclass_core.services.config import ROOT_DIR

class DocumentMathError(ValueError):
    pass
_VALIDATOR = "\nconst fs = require('node:fs');\nconst katex = require('katex');\nrequire('katex/contrib/mhchem');\nconst formulas = JSON.parse(fs.readFileSync(0, 'utf8'));\nconst errors = [];\nformulas.forEach(([latex, displayMode], index) => {\n  try {\n    katex.renderToString(latex, {\n      displayMode, throwOnError: true, strict: 'ignore', trust: false,\n      maxExpand: 1000, maxSize: 100,\n    });\n  } catch (error) {\n    errors.push({index, message: String(error.message).slice(0, 400)});\n  }\n});\nprocess.stdout.write(JSON.stringify(errors));\n"

def document_formulas(document: BoardDocument) -> tuple[tuple[str, bool], ...]:
    result: list[tuple[str, bool]] = []

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        if node.get('type') in {'inlineMath', 'blockMath'}:
            result.append((str(node.get('attrs', {}).get('latex') or ''), node['type'] == 'blockMath'))
        for child in node.get('content', []):
            walk(child)
    walk(document.content_json)
    return tuple(result)

# Cache only successful renders, by the actual input to this locked KaTeX runtime.
# Never cache service failures. A new document version can reuse unchanged formulas.
Formula = tuple[str, bool]
_valid: dict[Formula, None] = {}
_lock = Lock()


def formula_errors(formulas: tuple[Formula, ...]) -> dict[Formula, str]:
    with _lock:
        pending = tuple(dict.fromkeys(f for f in formulas if f not in _valid))
    if not pending:
        return {}
    node = shutil.which("node")
    if not node:
        raise DocumentMathError("Formula syntax checking is unavailable.")
    try:
        result = subprocess.run(
            [node, "-e", _VALIDATOR], input=json.dumps(pending), text=True,
            capture_output=True, timeout=10, cwd=ROOT_DIR, check=True,
        )
        errors = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise DocumentMathError("Formula syntax checking failed.") from exc
    failed = {pending[row["index"]]: row["message"] for row in errors}
    with _lock:
        for pair in pending:
            if pair not in failed and len(pair[0]) <= 4096:
                _valid[pair] = None
        while len(_valid) > 2048:
            _valid.pop(next(iter(_valid)))
    return failed


def validate_document_math(document: BoardDocument) -> None:
    formulas = document_formulas(document)
    errors = formula_errors(formulas)
    for index, pair in enumerate(formulas, 1):
        if pair in errors:
            raise DocumentMathError(f"Formula {index}: {errors[pair]}.")
