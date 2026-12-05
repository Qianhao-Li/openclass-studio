import { useEffect, useRef, useState } from "react";
import { useStudioApi } from "../../contexts/studio-api-context";
import { basePlotSpec, type BaseEquation } from "../../lib/formula-plot/equation";

export function FormulaPlotPreview({ equation, onClose }: { equation: BaseEquation; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const client = useStudioApi();
  const [srcdoc, setSrcdoc] = useState("");
  const [status, setStatus] = useState("Preparing the graph…");

  useEffect(() => {
    dialog.current?.showModal();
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

  function close() {
    dialog.current?.close();
    onClose();
  }

  return (
    <dialog ref={dialog} onCancel={(event) => {
      event.preventDefault();
      close();
    }} aria-label="Formula plot"
      className="m-auto w-[min(48rem,calc(100vw-2rem))] max-h-[90vh] overflow-auto rounded-xl border border-gray-200 bg-white p-4 shadow-lg backdrop:bg-black/30">
      <div className="flex items-center justify-between gap-4 pb-2">
        <h3 className="font-semibold">Formula plot</h3>
        <button type="button" className="rounded border border-gray-200 px-3 py-1" onClick={close}>
          Close plot
        </button>
      </div>
      <p role="status" className="text-sm text-gray-600">{status}</p>
      {srcdoc && <iframe ref={frame} title="Interactive formula plot" srcDoc={srcdoc} sandbox="allow-scripts"
        referrerPolicy="no-referrer" className="h-[470px] w-full border-0" />}
    </dialog>
  );
}
