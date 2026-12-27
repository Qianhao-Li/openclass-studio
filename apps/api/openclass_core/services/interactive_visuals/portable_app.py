"""Resolve an explicitly attached, content-addressed HTML application for a board."""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import zlib

MAX_COMPRESSED = 2 * 1024 * 1024
MAX_HTML = 4 * 1024 * 1024


def app_document_key(payload):
    key = payload.get("documentKey")
    if key is None:
        return None
    if (
        not isinstance(key, str)
        or not key.strip()
        or len(key) > 128
        or "html" in payload
    ):
        raise ValueError("Choose one inline HTML document or one named app resource")
    return key


def check_app_resource(resource):
    if not isinstance(resource, dict) or set(resource) != {
        "encoding",
        "bytes",
        "sha256",
        "data",
    }:
        raise ValueError("Invalid retained app resource")
    size, digest, encoded = resource["bytes"], resource["sha256"], resource["data"]
    if (
        resource["encoding"] != "gzip-base64"
        or type(size) is not int
        or not 0 < size <= MAX_HTML
        or not isinstance(digest, str)
        or not re.fullmatch(r"[a-f0-9]{64}", digest)
        or not isinstance(encoded, str)
        or not 0 < len(encoded) <= 4 * ((MAX_COMPRESSED + 2) // 3)
    ):
        raise ValueError("Invalid app resource encoding, size or checksum")


def read_app_document(spec):
    key = app_document_key(spec.payload)
    if key is None:
        source = spec.payload.get("html")
        if not isinstance(source, str) or not source.strip():
            raise ValueError("A portable app requires a retained HTML document")
        return source
    resource = spec.datasets.get(key)
    check_app_resource(resource)
    try:
        compressed = base64.b64decode(resource["data"], validate=True)
        if len(compressed) > MAX_COMPRESSED:
            raise ValueError("Retained app exceeds its compressed budget")
        decoder = zlib.decompressobj(zlib.MAX_WBITS | 16)
        content = decoder.decompress(compressed, resource["bytes"] + 1)
        if (
            not decoder.eof
            or decoder.unused_data
            or decoder.unconsumed_tail
            or len(content) != resource["bytes"]
            or hashlib.sha256(content).hexdigest() != resource["sha256"]
        ):
            raise ValueError(
                "Retained app document does not match its size and checksum"
            )
        source = content.decode("utf-8")
    except (binascii.Error, UnicodeError, zlib.error) as exc:
        raise ValueError("Cannot decode the retained app document") from exc
    if not source.strip():
        raise ValueError("A portable app requires a nonempty document")
    return source
