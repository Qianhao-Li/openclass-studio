"use client";

import { ApiRequestError } from "../../lib/api";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useWorkspacePrincipal } from "../../contexts/studio-host-context";
import { useStudioApi } from "../../contexts/studio-api-context";
import type { AIModelSelection, SourceIngestionRecord } from "../../types";

type SourceImportInput = { title: string; catalogModel: AIModelSelection | null } & (
  | { file: File }
  | { sourceUri: string; connectionId?: string }
);

type ImportStatus =
  | { status: "queued" }
  | { status: "uploading"; progress: number }
  | { status: "importing" }
  | { status: "failed"; error?: string; restored?: boolean };

export type SourceImportRequest = { id: number; label: string } & ImportStatus;

type Entry = { id: number; input: SourceImportInput; packageId: string; requestId: string; retryImport?: boolean };

type ImportQueue = {
  controller: AbortController;
  failed: Map<number, Entry>;
  local: Set<string>;
  active: number;
  activeFiles: number;
  pending: Entry[];
};

const MAX_ACTIVE_IMPORTS = 4;
const MAX_ACTIVE_FILES = 3;

export function useSourceImports(
  packageId: string,
  disabled: boolean,
  onImported: (record: SourceIngestionRecord, targetPackageId: string) => void,
) {
  const api = useStudioApi();
  const ownerId = useWorkspacePrincipal()?.id;
  const scope = useMemo(() => ({ api, ownerId }), [api, ownerId]);
  const [state, setState] = useState<{ scope: typeof scope; requests: SourceImportRequest[] }>({ scope, requests: [] });
  const activeScope = useRef<typeof scope | null>(null);
  const queueRef = useRef<ImportQueue | null>(null);
  const nextId = useRef(0);
  const onImportedRef = useRef(onImported);
  const requests = state.scope === scope ? state.requests : [];

  useLayoutEffect(() => {
    onImportedRef.current = onImported;
  }, [onImported]);

  useLayoutEffect(() => {
    activeScope.current = scope;
    queueRef.current = { active: 0, activeFiles: 0, pending: [], failed: new Map(), local: new Set(), controller: new AbortController() };
    return () => {
      queueRef.current?.controller.abort();
      activeScope.current = null;
      queueRef.current = null;
    };
  }, [scope]);

  function updateRequests(update: (requests: SourceImportRequest[]) => SourceImportRequest[]) {
    if (activeScope.current !== scope) return;
    setState((current) => ({ scope, requests: update(current.scope === scope ? current.requests : []) }));
  }

  function setStatus(id: number, status: ImportStatus) {
    updateRequests((current) => current.map((item) => item.id === id ? { id, label: item.label, ...status } : item));
  }

  function removeRequest(id: number) {
    updateRequests((current) => current.filter((item) => item.id !== id));
  }

  async function importSource(entry: Entry, queue: ImportQueue) {
    const { id, input, packageId: targetPackageId, requestId, retryImport } = entry;
    setStatus(id, "file" in input ? { status: "uploading", progress: 0 } : { status: "importing" });
    try {
      const record = await api.importPackageSource(targetPackageId, { ...input, requestId, retryImport }, {
        signal: queue.controller.signal,
        onUploadProgress: (progress) => setStatus(id, { status: "uploading", progress }),
      });
      if (activeScope.current !== scope) return;
      removeRequest(id);
      onImportedRef.current(record, targetPackageId);
    } catch (error) {
      if (queue !== queueRef.current) return;
      queue.failed.set(id, entry);
      setStatus(id, { status: "failed", error: error instanceof Error ? error.message : undefined });
    }
  }

  function startPending(queue: ImportQueue) {
    if (queueRef.current !== queue) return;
    while (queue.pending.length && queue.active < MAX_ACTIVE_IMPORTS) {
      // Keep one request available for a link even when the file queue is full.
      const index = queue.pending.findIndex(({ input }) => queue.activeFiles < MAX_ACTIVE_FILES || !("file" in input));
      if (index < 0) return;
      const [next] = queue.pending.splice(index, 1);
      const isFile = "file" in next.input;
      queue.active++;
      if (isFile) queue.activeFiles++;
      void importSource(next, queue).finally(() => {
        queue.active--;
        if (isFile) queue.activeFiles--;
        startPending(queue);
      });
    }
  }

  function submit(inputs: SourceImportInput[]) {
    const queue = queueRef.current;
    if (!queue || disabled || activeScope.current !== scope || !inputs.length) return;
    const imports = inputs.map((input) => {
      const id = ++nextId.current;
      const requestId = crypto.randomUUID();
      queue.local.add(requestId);
      queue.pending.push({ id, input, packageId, requestId });
      const label = "file" in input ? input.file.name : input.sourceUri;
      return { id, label, status: "queued" } satisfies SourceImportRequest;
    });
    updateRequests((current) => [...current, ...imports]);
    startPending(queue);
  }

  function retry(id: number) {
    const queue = queueRef.current;
    const entry = queue?.failed.get(id);
    if (!entry || !queue || disabled || activeScope.current !== scope) return;
    // Consume the failed entry before yielding to React or to the network.
    queue.failed.delete(id);
    queue.pending.push({ ...entry, retryImport: true });
    setStatus(id, { status: "queued" });
    startPending(queue);
  }

  function dismiss(id: number) {
    queueRef.current?.failed.delete(id);
    removeRequest(id);
  }

  useEffect(() => {
    const queue = queueRef.current;
    if (!queue || disabled || !packageId) return;
    let disposed = false;
    void api.pendingSourceImports(packageId, queue.controller.signal).then((result) => {
      if (disposed || queue !== queueRef.current || !Array.isArray(result?.items)) return;
      for (const item of result.items) {
        if (queue.local.has(item.import_request_id) || !["running", "queued", "needs_check"].includes(item.state)) continue;
        queue.local.add(item.import_request_id);
        const id = ++nextId.current;
        const label = "#" + item.import_request_id.slice(0, 8);
        setState(current => ({ scope, requests: [
          ...(current.scope === scope ? current.requests : []), { id, label, status: "importing" },
        ] }));
        void api.resumeSourceImport(packageId, item, queue.controller.signal).then(record => {
          if (queue !== queueRef.current) return;
          setState(current => ({ ...current, requests: current.requests.filter(r => r.id !== id) }));
          onImportedRef.current(record, packageId);
        }).catch((error: Error) => {
          if (queue !== queueRef.current) return;
          setState(current => ({ ...current, requests: current.requests.map(r =>
            r.id === id ? { id, label, status: "failed", restored: true, error: error.message } : r) }));
        });
      }
    }).catch((error: unknown) => {
      if (disposed || queue !== queueRef.current || queue.controller.signal.aborted) return;
      // Old servers do not implement the recovery endpoint.
      if (error instanceof ApiRequestError && [404, 405].includes(error.status)) return;
      const id = ++nextId.current;
      setState(current => ({scope, requests: [...(current.scope === scope ? current.requests : []),
        {id, label: "Sources", status: "failed", restored: true, error: "Unable to check pending imports. Refresh to check again."}]}));
    });
    return () => { disposed = true; };
  }, [api, disabled, packageId, scope]);

  return { requests, submit, retry, dismiss };
}
