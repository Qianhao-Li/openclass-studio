import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useStudioApi } from "../../contexts/studio-api-context";
import { basePlotSpec, type BaseEquation } from "../../lib/formula-plot/equation";

export function FormulaPlotPreview({ equation, onClose }: { equation: BaseEquation; onClose: () => void }) {
  const closeButton = useRef<HTMLButtonElement>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const client = useStudioApi();
  const [srcdoc, setSrcdoc] = useState("");
  const [status, setStatus] = useState("Preparing the graph…");

  useEffect(() => {
    const previous = document.activeElement;
    closeButton.current?.focus({ preventScroll: true });
    return () => {
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus({ preventScroll: true });
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const channel = crypto.randomUUID();
    window.addEventListener("message", (event) => {
      if (event.source !== frame.current?.contentWindow || event.origin !== "null" || event.data?.channel !== channel) return;
      if (event.data.type === "ready") setStatus("");
      if (event.data.type === "error") setStatus("The selected equation could not be drawn.");
    }, { signal: controller.signal });
    void client.request<{ shell: string }>("/api/documents/formula-preview", { signal: controller.signal })
      .then(({ shell }) => {
        if (controller.signal.aborted) return;
        const config = JSON.stringify({ spec: basePlotSpec(equation), channel, images: {} }).replace(/</g, "\\u003c");
        setSrcdoc(shell.replace("__OC_FORMULA_DATA__", () => config));
      }).catch(() => {
        if (!controller.signal.aborted) setStatus("The plot renderer is unavailable.");
      });
    return () => controller.abort();
  }, [client, equation]);

  return createPortal(
    <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/30 p-4"
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.stopPropagation();
          onClose();
        }
      }}>
      <section role="dialog" aria-modal="true" aria-label="Formula plot"
        className="w-full max-w-3xl max-h-[90vh] overflow-auto rounded-xl border border-gray-200 bg-white p-4 shadow-lg">
        <div className="flex items-center justify-between gap-4 pb-2">
          <h3 className="font-semibold">Formula plot</h3>
          <button ref={closeButton} type="button" className="rounded border border-gray-200 px-3 py-1" onClick={onClose}>
            Close plot
          </button>
        </div>
        <p role="status" className="text-sm text-gray-600">{status}</p>
        {srcdoc && <iframe ref={frame} title="Interactive formula plot" srcDoc={srcdoc} sandbox="allow-scripts"
          referrerPolicy="no-referrer" className="h-[470px] w-full border-0" />}
      </section>
    </div>,
    document.body,
  );
}
