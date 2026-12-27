"""Inline scripts in explicitly imported OpenUI examples run only inside an opaque child frame."""

import base64
import hashlib
import json
import re
from html.parser import HTMLParser

_HTML_ARGUMENT = re.compile(r'\bHtmlView\s*\(\s*("(?:\\.|[^"\\])*")')


class InlineScripts(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.body = None
        self.hashes = set()

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.body = [] if "src" not in dict(attrs) else None

    def handle_data(self, data):
        if self.body is not None:
            self.body.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.body is not None:
            data = "".join(self.body).replace("\r\n", "\n").replace("\r", "\n").encode()
            self.hashes.add(
                "'sha256-"
                + base64.b64encode(hashlib.sha256(data).digest()).decode()
                + "'"
            )
            self.body = None


def child_script_hashes(spec):
    documents = []
    if spec.engine == "answer-ui":
        from .openui_actions import literal_scene_sources

        return sorted(
            {
                "'sha256-"
                + base64.b64encode(
                    hashlib.sha256(
                        source.replace("\r\n", "\n").replace("\r", "\n").encode()
                    ).digest()
                ).decode()
                + "'"
                for source in literal_scene_sources(spec.payload)
            }
        )
    if spec.engine == "openui" and "HtmlView" in spec.payload:
        documents = [
            json.loads(match[1]) for match in _HTML_ARGUMENT.finditer(spec.payload)
        ]
    elif spec.engine == "mcp-app":
        from .portable_app import read_app_document
        documents = [read_app_document(spec)]
    elif spec.engine == "a2ui":
        frames = spec.datasets.get("boardFrames", {})
        for message in spec.payload.get("messages", []):
            if not isinstance(message, dict):
                continue
            for key in ("createSurface", "updateComponents", "surfaceUpdate"):
                update = message.get(key)
                if not isinstance(update, dict) or not isinstance(
                    update.get("components"), list
                ):
                    continue
                for part in update["components"]:
                    if not isinstance(part, dict):
                        continue
                    if part.get("component") == "McpApp":
                        documents.append(part.get("htmlContent"))
                    component = part.get("component")
                    if isinstance(component, dict) and isinstance(component.get("WebFrame"), dict):
                        url = component["WebFrame"].get("url")
                        if isinstance(url, str) and isinstance(frames, dict):
                            documents.append(frames.get(url))
                    if (
                        part.get("component") == "WebFrame"
                        and isinstance(frames, dict)
                        and isinstance(part.get("url"), str)
                    ):
                        documents.append(frames.get(part["url"]))
    hashes = set()
    for document in documents:
        if isinstance(document, str):
            parser = InlineScripts()
            parser.feed(document)
            parser.close()
            hashes.update(parser.hashes)
    return sorted(hashes)


def runtime_child_hashes(spec, dependencies):
    hashes = set(child_script_hashes(spec))
    for role in ("boot", "start"):
        digest = dependencies.get(role)
        if isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest):
            hashes.add(
                "'sha256-" + base64.b64encode(bytes.fromhex(digest)).decode() + "'"
            )
    return sorted(hashes)
