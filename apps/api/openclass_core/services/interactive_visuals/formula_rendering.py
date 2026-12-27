"""Connect a reviewed mathematical specification to the bundled JSXGraph renderer."""
from __future__ import annotations

from openclass_core.services.ai_logging import ai_usage_logger
from .content_model import ContentBinding
from .content_review import check_cancelled
from .models import InteractiveVisualArtifact, VisualSource
from .runtime import ROOT, STATIC, runtime_source, runtime_styles


def render_formula_plot(spec, *, verifier, is_cancelled=None, interaction_evidence=None):
    check_cancelled(is_cancelled)
    vendor = ROOT / ".cache/interactive-visuals/jsxgraph.js"
    if not vendor.is_file():
        raise RuntimeError("JSXGraph is unavailable; run npm run build:interactive-runtime")
    return verify_formula(spec, vendor.read_text(), verifier, is_cancelled, interaction_evidence)


def plot_source(explanation, coverage):
    return VisualSource(
        html='<div id="oc-function-plot" class="oc-space" data-oc-primary></div><dl></dl>',
        css=("#oc-function-plot{height:clamp(260px,48vw,390px);width:100%;position:relative;"
             "overflow:hidden;touch-action:none}#oc-scene dl{margin:0;padding:.65rem;overflow-wrap:anywhere}"
             "#oc-scene dt{font-weight:600}#oc-scene dd{margin:0 0 .65rem;font-variant-numeric:tabular-nums}"),
        javascript=(STATIC / "formula-plot.js").read_text(), explanation=explanation, coverage=coverage,
    )


def verify_formula(spec, vendor_script, verifier, is_cancelled, interaction_evidence=None):
    coverage = [ContentBinding(content_id=item.id, selector=f'[data-plot-value="{item.id}"]',
                observation_keys=[item.id]) for item in spec.content_model.elements]
    source = plot_source(spec.description, coverage)
    artifact = InteractiveVisualArtifact(
        version="1.3", spec=spec, source=source, vendor_javascript=vendor_script,
        runtime_javascript=runtime_source(), runtime_css=runtime_styles(),
    )
    evidence = {}
    result = verifier(artifact, is_cancelled=is_cancelled, evidence_sink=evidence)
    check_cancelled(is_cancelled)
    ai_usage_logger.log_event("formula_plot_verified", renderer="jsxgraph", dimension=spec.dimension,
        probes_checked=len(evidence.get("probes", [])),
        control_gestures_checked=len(evidence.get("control_interactions", [])),
        camera_gestures_checked=bool(evidence.get("camera_interactions")))
    if interaction_evidence is not None:
        interaction_evidence.update(evidence)
    return result
