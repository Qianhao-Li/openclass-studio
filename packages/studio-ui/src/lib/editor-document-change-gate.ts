import { DOMSerializer, type Node } from "@tiptap/pm/model";
import type { BoardDocument } from "../types";

export function editorDocumentMatchesJson(document: Node, json: Record<string, unknown>) {
  try { return document.eq(document.type.schema.nodeFromJSON(json)); }
  catch { return false; }
}

/** ProseMirror shares untouched immutable blocks between versions. Serialize only the
 * changed blocks, synchronously, so a save or navigation can always see the latest input. */
export class BoardProjection {
  private readonly blocks = new WeakMap<Node, string>();
  private readonly pending = new WeakSet<object>();

  html(doc: Node) {
    const serializer = DOMSerializer.fromSchema(doc.type.schema);
    const parts: string[] = [];
    let container: HTMLDivElement | undefined;
    doc.forEach((block) => {
      let html = this.blocks.get(block);
      if (html === undefined) {
        container ??= document.createElement("div");
        container.replaceChildren(serializer.serializeNode(block));
        html = container.innerHTML;
        this.blocks.set(block, html);
      }
      parts.push(html);
    });
    return parts.join("");
  }

  json(doc: Node) {
    const value = doc.toJSON() as Record<string, unknown>;
    this.pending.add(value);
    return value;
  }

  matches(doc: Node, json: Record<string, unknown>) {
    // React can return an earlier keystroke after the editor has already applied the next one.
    // Consume that local echo once. New external snapshots still go through the document comparison.
    return this.pending.delete(json) || editorDocumentMatchesJson(doc, json);
  }
}

/** UI transactions and editor serialization are not learning-content edits. */
export class EditorDocumentChangeGate {
  private documentId: string | null = null;
  private document: Node | null = null;
  private sourceTree: Node | null = null;
  private sourceContent: Pick<BoardDocument, "content_json" | "content_html" | "content_text"> | null = null;

  hydrate(documentId: string, document: Node, source: BoardDocument) {
    // Parent echoes of an emitted edit are not a new external source document.
    if (this.documentId !== documentId || !this.document?.eq(document)) {
      this.sourceTree = document;
      this.sourceContent = { content_json: source.content_json, content_html: source.content_html, content_text: source.content_text };
    }
    this.documentId = documentId;
    this.document = document;
  }

  originalContent(documentId: string, document: Node) {
    return this.documentId === documentId && this.sourceTree?.eq(document) ? this.sourceContent : null;
  }

  accept(documentId: string, docChanged: boolean, document: Node) {
    if (!docChanged || documentId !== this.documentId || !this.document || this.document.eq(document)) return false;
    this.document = document;
    return true;
  }
}
