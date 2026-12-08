"""Build browser-only documents. Generated scripts never enter the host document."""
from __future__ import annotations

import base64
import hashlib
import html
import json
import re
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from openclass_core.services.interactive_visuals.models import InteractiveVisualArtifact, VisualSource

STATIC = Path(__file__).with_name("static")
ROOT = Path(__file__).resolve().parents[5]


def runtime_source() -> str:
    return (STATIC / "three-primitives.js").read_text() + "\n" + (STATIC / "runtime.js").read_text()


def runtime_styles() -> str:
    return (STATIC / "runtime.css").read_text()


def vendor_source(dimension: str) -> str:
    if dimension != "3d":
        return ""
    path = ROOT / ".cache/interactive-visuals/three.js"
    if not path.exists():
        raise ValueError("3D runtime is unavailable; run npm run build:interactive-runtime")
    return path.read_text()





class _Markup(HTMLParser):
    def handle_starttag(self, tag, attrs):
        if tag.lower() in {"script", "iframe", "object", "embed", "base", "meta", "link", "form", "foreignobject", "animate", "animatemotion", "animatetransform", "video", "audio"}:
            raise ValueError("Interactive markup contains an unsupported active element")
        for name, value in attrs:
            if name.lower().startswith("on") or name.lower() in {"srcdoc", "action", "formaction", "ping"}:
                raise ValueError("Interactive markup contains an executable attribute")
            if name.lower() in {"src", "href", "xlink:href"} and value and not value.startswith(("#", "data:image/")):
                raise ValueError("Interactive markup must use bundled resources")
    handle_startendtag = handle_starttag


def validate_source(source: VisualSource) -> None:
    _Markup().feed(source.html)
    if re.search(r"@import|url\s*\(|@keyframes|\banimation\s*:", source.css, re.I):
        raise ValueError("Interactive styles use bundled resources and the platform timeline")
    if "</script" in source.javascript.lower():
        raise ValueError("Interactive script must not close its containing element")
    if re.search(r"\b(?:requestAnimationFrame|setInterval|setTimeout)\s*\(|\b(?:Date|performance)\.now\s*\(|Math\.random\s*\(", source.javascript):
        raise ValueError("Temporal state must use the platform timeline and deterministic random(index)")


@lru_cache(maxsize=1)
def reading_capture_source() -> str:
    return (STATIC.parents[5] / ".cache" / "interactive-visuals" / "reading-capture.js").read_text(encoding="utf-8")


def reading_relay(channel_expression):
    """Forward a one-shot export request through the opaque wrapper, bound to its parent."""
    return ("addEventListener('message',e=>{if(e.source===parent&&e.data?.channel===" + channel_expression
            + "&&e.data.type==='openclass-reading-snapshot'&&e.ports[0])"
            "document.querySelector('iframe').contentWindow.postMessage(e.data,'*',[e.ports[0]]);});")


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def _policy(scripts: list[str], *, frames: str = "'none'") -> str:
    hashes = " ".join("'sha256-" + base64.b64encode(hashlib.sha256(s.encode()).digest()).decode() + "'" for s in scripts if s)
    return (f"default-src 'none'; script-src {hashes}; style-src 'unsafe-inline'; img-src data: blob:; "
            f"font-src data:; connect-src 'none'; frame-src {frames}; worker-src 'none'; "
            "object-src 'none'; base-uri 'none'; form-action 'none'; webrtc 'block'")


def inner_document(artifact: InteractiveVisualArtifact, *, channel="offline") -> str:
    validate_source(artifact.source)
    return _reader_document(artifact.source, artifact.vendor_javascript, artifact.runtime_javascript, artifact.runtime_css,
                            _json({"spec": artifact.spec.model_dump(mode="json"), "images": artifact.images, "channel": channel}),
                            formula=bool(artifact.spec.formula_plot))


def _plot_source(explanation, coverage):
    return VisualSource(
        html='<div id="oc-function-plot" class="oc-space" data-oc-primary></div><dl></dl>',
        css=("#oc-function-plot{height:clamp(260px,48vw,390px);width:100%;position:relative;"
             "overflow:hidden;touch-action:none}#oc-scene dl{margin:0;padding:.65rem;overflow-wrap:anywhere}"
             "#oc-scene dt{font-weight:600}#oc-scene dd{margin:0 0 .65rem;font-variant-numeric:tabular-nums}"),
        javascript=(STATIC / "formula-plot.js").read_text(), explanation=explanation, coverage=coverage,
    )


@lru_cache(maxsize=1)
def formula_preview_shell():
    vendor = (STATIC.parents[5] / ".cache/interactive-visuals/jsxgraph.js").read_text()
    # The CSP hashes only fixed platform scripts. The browser fills an inert JSON element.
    return _reader_document(_plot_source("Formula preview", []), vendor, (STATIC / "runtime.js").read_text(), (STATIC / "runtime.css").read_text(),
                            'JSON.parse(document.getElementById("oc-plot-config").textContent)', formula=True,
                            data_slot='<script type="application/json" id="oc-plot-config">__OC_FORMULA_DATA__</script>')


def _reader_document(source, vendor, runtime, styles, config_expression, *, formula, data_slot=""):
    # Some readers predate the CSP WebRTC directive. Disable peer transports
    # before executing any code supplied by an imported artifact.
    config = ("for(const k of ['RTCPeerConnection','webkitRTCPeerConnection','mozRTCPeerConnection','WebTransport'])"
              "{Object.defineProperty(window,k,{value:undefined,writable:false,configurable:false});}window.__OC_CONFIG=" +
              config_expression + ";")
    # Reader-owned chrome applies to historical resources without changing their bytes or learning state.
    layout_style = (STATIC / "layout.css").read_text()
    layout_script = (STATIC / "layout.js").read_text()
    wheel = (STATIC / "formula-wheel.js").read_text() if formula else ""
    scripts = [config, reading_capture_source(), vendor, runtime, source.javascript, wheel, layout_script]
    return (
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="' + html.escape(_policy(scripts), quote=True) + '">'
        '<style>' + styles.replace("</", "<\\/") + '</style><style>' + source.css.replace("</", "<\\/") + '</style>'
        '<style>' + layout_style + '</style></head><body><main data-oc-layout="adjacent"><h2 id="oc-title"></h2><div id="oc-scene" tabindex="0">' + source.html +
        '</div><aside id="oc-panel" aria-label="参数与播放 / Controls"><h3 id="oc-panel-title">参数与播放 / Controls</h3>'
        '<div id="oc-controls"></div><div id="oc-timeline"></div></aside><p id="oc-status" role="status"></p>'
        '<details><summary>模型说明 / Model assumptions</summary><div id="oc-notes"></div></details></main>' + data_slot +
        "".join("<script>" + script + "</script>" for script in scripts if script) + '</body></html>'
    )


def sandbox_document(artifact: InteractiveVisualArtifact, *, channel="offline") -> str:
    # The trusted outer document supplies a stricter frame-src policy than the
    # application (whose payment/login frames have unrelated permissions).
    nested = inner_document(artifact, channel=channel)
    relay = ("const channel=" + _json(channel) + ";window.addEventListener('message',event=>{"
             "if(event.source!==document.querySelector('iframe').contentWindow||event.data?.channel!==channel)return;"
             "if(event.data.type==='layout'){const height=Number(event.data.height);"
             "if(Number.isFinite(height))parent.postMessage({channel,type:'layout',height:Math.max(280,Math.min(1000,height))},'*');return;}"
             "if(event.data.type==='board_reading'){parent.postMessage(event.data,'*');return;}if(!['ready','error'].includes(event.data.type))return;"
             "parent.postMessage({channel,type:event.data.type,message:String(event.data.message||'').slice(0,500)},'*');});")
    relay += reading_relay(_json(channel))
    return ('<!doctype html><html><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="' + html.escape(_policy([*re.findall(r"<script>([\s\S]*?)</script>", nested), relay]), quote=True) + '">'
            '<style>html,body,iframe{margin:0;width:100%;height:100%;border:0}body{overflow:hidden}</style>'
            '</head><body><iframe title="Interactive learning visualization" sandbox="allow-scripts" referrerpolicy="no-referrer" srcdoc="' +
            html.escape(nested, quote=True) + '"></iframe><script>'+relay+'</script></body></html>')
