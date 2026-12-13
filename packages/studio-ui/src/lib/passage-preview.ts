import type { BoardDocument } from "../types";

type Node = { type?: string; text?: string; marks?: unknown[]; content?: Node[]; attrs?: Record<string, unknown> };

// A patch is provisional, relative to the original document at send time. Never
// apply the next preview to the previous one or let it enter the save pipeline.
export function passagePreview(lessonId: string, turnId: string | null | undefined) {
  let sequence = 0;
  return (base: BoardDocument, patch: Record<string, unknown>): BoardDocument | null => {
    const { document_id, lesson_id, turn_id, index, paragraphs, seq, original } = patch;
    if (lessonId !== lesson_id || !turnId || turnId !== turn_id || base.id !== document_id ||
        patch.persisted !== false || typeof seq !== "number" || !Number.isSafeInteger(seq) ||
        seq <= sequence || typeof index !== "number" || !Number.isSafeInteger(index) || index < 0 ||
        !Array.isArray(paragraphs) || typeof original !== "string" || !original ||
        paragraphs.some(p => typeof p !== "string" || !p.trim()) || paragraphs.join("").length > 16000) {
      return null;
    }
    const blocks = base.content_json?.content as Node[] | undefined;
    if (!Array.isArray(blocks)) return null;
    const source = blocks[index];
    if (source?.type !== "paragraph" || !source.content?.length ||
        source.content.some(n => n.type !== "text" || n.marks?.length) ||
        source.content.map(n => n.text).join("").trim() !== original) return null;
    sequence = seq;
    if (!paragraphs.length) return base;
    const content = blocks.slice();
    content.splice(index, 1, ...paragraphs.map((text: string, i: number) => ({
      type: "paragraph",
      ...(i === 0 && source.attrs ? { attrs: source.attrs } : {}),
      content: [{ type: "text", text }],
    })));
    // The editor uses structured nodes. No HTML from the model is parsed.
    const unique = base.content_text.split(original);
    const text = unique.length === 2 ? unique.join(paragraphs.join("\n\n"))
      : content.map(n => n.content?.map(c => c.text ?? "").join("") ?? "").join("\n\n");
    return { ...base, content_json: { ...base.content_json, content }, content_text: text, content_html: "" };
  };
}
