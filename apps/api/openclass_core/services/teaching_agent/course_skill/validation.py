"""Pure text checks extracted from openclass-course scripts/course.py (MIT)."""
import re


def need(ok, message):
    if not ok:
        raise ValueError(message)


def nonempty(v):
    return isinstance(v, str) and bool(v.strip())


def check_text(s):
    need(nonempty(s), "正文或问答为空")
    clean = re.sub(r"(?ms)^~~~.*?^~~~[ \t]*$|^\x60{3}.*?^\x60{3}[ \t]*$|\x60[^\x60\n]*\x60", "", s)
    need(
        not re.search(
            r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]|</?[A-Za-z][\w-]*(?:\s[^<>]*?)?/?>|!\[[^\]]*\]\(",
            clean,
        ),
        "正文含控制字符、HTML 或外部图片",
    )
    need(
        not re.search(r"[\t\r\n](?:rac|ext|imes|heta|ight|egin|u|abla|eq|cdot)\b", clean),
        "疑似 JSON 转义损坏，核对原式并用 JSON 序列化器写入",
    )
