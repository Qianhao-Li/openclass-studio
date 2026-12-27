"""Shared presentation contract for learner-facing mathematical explanations."""

CHAT_MATH_FORMAT_CONTRACT = r"""
Mathematical presentation in the learner-facing reply (including `chatbot_message`):
- Write real mathematical expressions as LaTeX, using `$...$` for inline mathematics.
- Put each standalone equation or derivation in a display block: an opening `$$` on its own
  line, the LaTeX on following lines, and a closing `$$` on its own line. Leave a blank line
  before and after the block. Use `aligned` or `cases` when the mathematics needs that structure.
- Use `\frac{...}{...}` for fractions and braces for powers and subscripts. A key final result
  may use `\boxed{...}`. Preserve all conditions, domains, signs and mathematical meaning.
- Do not switch to unformatted ASCII equations in later replies, and do not put mathematics
  in backticks, code fences, HTML or images. Ordinary prose, dates, prices, paths, workflow
  arrows, source code and explicitly requested literal notation remain ordinary text or code.
- These are display conventions only; they do not authorize changing the board or widening
  the supplied teaching or source scope. Do not wrap the entire reply in a code fence.
""".strip()
