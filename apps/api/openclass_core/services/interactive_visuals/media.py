"""Decode author-selected teaching media once, before it becomes a course resource."""

from __future__ import annotations

import base64
import re

from openclass_core.services.board_asset_store import _validate_board_raster

MAX_FILE = 6 * 1024 * 1024
MAX_TOTAL = 12 * 1024 * 1024
FORMATS = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
    "audio/mpeg",
    "audio/ogg",
    "audio/wav",
    "video/mp4",
    "video/webm",
}
_URI = re.compile(r"data:([\w+.-]+/[\w+.-]+);base64,")


def media_bytes(uri: str) -> tuple[str, bytes]:
    match = _URI.match(uri)
    if not match or match[1] not in FORMATS or len(uri) - match.end() > (MAX_FILE + 2) // 3 * 4:
        raise ValueError("Unsupported or oversized teaching media")
    data = base64.b64decode(uri[match.end() :], validate=True)
    mime = match[1]
    if not data or len(data) > MAX_FILE:
        raise ValueError("Empty or oversized teaching media")
    if mime.startswith("image/"):
        _validate_board_raster(data, mime)
    else:
        signatures = {
            "audio/mpeg": data.startswith(b"ID3")
            or (len(data) > 1 and data[0] == 255 and data[1] & 0xE0 == 0xE0),
            "audio/ogg": data.startswith(b"OggS"),
            "audio/wav": data.startswith(b"RIFF") and data[8:12] == b"WAVE",
            "video/mp4": data[4:8] == b"ftyp",
            "video/webm": data.startswith(b"\x1aE\xdf\xa3"),
        }
        if not signatures[mime]:
            raise ValueError("The recording does not match its declared media type")
    return mime, data
