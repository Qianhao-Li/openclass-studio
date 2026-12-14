import { RotateCcw, X } from "lucide-react";

import { SourceProcessingProgress } from "./source-processing-progress";
import type { SourceImportRequest } from "../../hooks/course-studio/use-source-imports";

export function SourceImportRequestList({ requests, disabled, onRetry, onDismiss }: {
  requests: SourceImportRequest[];
  disabled: boolean;
  onRetry: (id: number) => void;
  onDismiss: (id: number) => void;
}) {
  if (!requests.length) return null;

  return (
    <ul className="space-y-2" aria-label={"Source imports"}>
      {requests.map((request) => (
        <li key={request.id} className="min-w-0 space-y-1.5 rounded-lg border border-gray-200 bg-white px-3 py-2">
          <div className="flex items-center justify-between gap-2">
            <span className="min-w-0 break-all text-xs font-medium text-gray-700" title={request.label}>{request.label}</span>
            {request.status === "failed" ? (
              <button
                type="button"
                aria-label={`Dismiss import error for ${request.label}`}
                onClick={() => onDismiss(request.id)}
                className="shrink-0 rounded p-0.5 text-gray-500 hover:bg-gray-100 hover:text-gray-900"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </div>
          {request.status === "queued" && <p role="status" className="text-xs text-gray-600">{"Waiting"}</p>}
          {request.status === "importing" && <SourceProcessingProgress label={"Importing link"} />}
          {request.status === "uploading" && (
            <SourceProcessingProgress
              label={request.progress === 100 ? "Saving uploaded file" : "Uploading data"}
              value={request.progress}
            />
          )}
          {request.status === "failed" && (
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p role="alert" className="min-w-0 flex-1 basis-40 break-words text-xs text-red-700">
                <span className="sr-only">{request.label} </span>
                {request.error || "Import failed"}
              </p>
              {!request.restored && (
                <button type="button" disabled={disabled} onClick={() => onRetry(request.id)}
                  aria-label={`Retry import for ${request.label}`}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-gray-200 bg-white px-2.5 py-1.5 text-xs font-medium text-gray-700 shadow-sm hover:bg-gray-50 focus-visible:outline-2 focus-visible:outline-blue-500 disabled:opacity-50">
                  <RotateCcw aria-hidden="true" className="h-3.5 w-3.5" />
                  {"Retry import"}
                </button>
              )}
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}
