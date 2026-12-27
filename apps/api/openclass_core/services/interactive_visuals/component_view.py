"""Render frozen component data using the version of the viewer packed in the course."""

from __future__ import annotations

import base64
import hashlib
import html
import re
from functools import lru_cache
from pathlib import Path
from .components import ComponentArtifact, runtime_name
from .runtime import _json, _policy, reading_capture_source, reading_relay


@lru_cache(maxsize=1)
def _surface_scripts():
    root = Path(__file__).with_name("static")
    return tuple((root / file).read_text() for file in ("surface-host.js", "surface-child.js"))


def component_parts(artifact: ComponentArtifact, read, *, channel="offline"):
    dependencies = {}
    for kind, digest in artifact.dependencies.items():
        raw = read(digest)
        if raw is None or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("The course is missing a verified component runtime")
        dependencies[kind] = raw.decode("utf-8")
    spec = artifact.resolved_spec(read)
    config = (
        "for(const name of ['RTCPeerConnection','webkitRTCPeerConnection','WebTransport'])"
        "{Object.defineProperty(window,name,{value:undefined,configurable:false});}"
        "window.__OC_BOARD__="
        + _json({"spec": spec.model_dump(mode="json"), "channel": channel})
        + ";"
    )
    script = re.sub(r"</script", lambda _: r"<\/script", dependencies["script"], flags=re.I)
    style = re.sub(r"</style", lambda _: r"<\/style", dependencies.get("style", ""), flags=re.I)
    embedded = (spec.engine == "activity" and isinstance(spec.payload, dict) and spec.payload.get("kind") == "target-game") or spec.engine in {"mcp-app", "a2ui", "answer-ui"} or (
        spec.engine == "openui" and isinstance(spec.payload, str) and re.search(r"\bHtmlView\s*\(", spec.payload))
    capture = reading_capture_source()
    child = ""
    if embedded:
        host, child = _surface_scripts()
        child += "\n" + capture
        config += "window.__OC_SURFACE_SOURCE__=" + _json(child) + ";\n" + host
    config += "\n" + capture
    policy = _policy([config, script, child])
    from .embedded_html import runtime_child_hashes

    hashes = runtime_child_hashes(spec, artifact.dependencies)
    if hashes:
        policy = policy.replace("script-src ", "script-src " + " ".join(hashes) + " ")
    key = runtime_name(spec)
    if key in {"json-render-three", "json-render-image", "json-render-pdf"}:
        policy = policy.replace("connect-src 'none'", "connect-src blob: data:").replace("script-src ", "script-src 'wasm-unsafe-eval' ")
    if key in {"map", "json-render-three", "json-render-pdf"}:
        policy = policy.replace("worker-src 'none'", "worker-src blob:").replace(
            "script-src ", "script-src blob: "
        )
    policy += "; media-src data: blob:"
    pieces = [
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="' + html.escape(policy, quote=True) + '">'
        "<style>html,body{margin:0;width:100%;background:transparent}body{overflow-x:hidden}</style><style>",
        {"asset": artifact.dependencies["style"]} if "style" in artifact.dependencies else "",
        '</style></head><body><main id="board-component"></main><script>' + config + "</script><script>",
        {"asset": artifact.dependencies["script"]},
        "</script></body></html>",
    ]
    resources = {artifact.dependencies["script"]: script}
    if "style" in artifact.dependencies:
        resources[artifact.dependencies["style"]] = style
    return pieces, resources


def component_page(artifact: ComponentArtifact, read, *, channel="offline"):
    pieces, resources = component_parts(artifact, read, channel=channel)
    return "".join(resources[piece["asset"]] if isinstance(piece, dict) else piece for piece in pieces)


def isolated_page(inner, channel, *, local_binary=False):
    relay = (
        "addEventListener('message',e=>{if(e.source===document.querySelector('iframe').contentWindow&&"
        "e.data?.channel==="
        + _json(channel)
        + "&&['ready','error','layout','action','board_surface','board_reading'].includes(e.data.type))parent.postMessage(e.data,'*');"
        "else if(e.source===parent&&e.data?.type==='board_viewport'&&e.data.channel===" + _json(channel)
        + ")document.querySelector('iframe').contentWindow.postMessage(e.data,'*')});"
    )
    relay += reading_relay(_json(channel))
    wasm = " 'wasm-unsafe-eval'" if local_binary else ""
    local_fetch = "blob: data:" if local_binary else "'none'"
    policy = (
        f"default-src 'none'; script-src 'unsafe-inline'{wasm} blob:; frame-src 'none'; style-src 'unsafe-inline'; "
        f"img-src data: blob:; font-src data:; media-src data: blob:; worker-src blob:; connect-src {local_fetch}; form-action 'none'; webrtc 'block'"
    )
    return (
        '<meta http-equiv="Content-Security-Policy" content="' + html.escape(policy, quote=True) + '">'
        "<style>html,body,iframe{width:100%;height:100%;margin:0;border:0}</style>"
        '<iframe sandbox="allow-scripts" referrerpolicy="no-referrer" srcdoc="'
        + html.escape(inner, quote=True)
        + '"></iframe><script>'
        + relay
        + "</script>"
    )
