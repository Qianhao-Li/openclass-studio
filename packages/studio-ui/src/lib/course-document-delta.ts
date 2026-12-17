import type { BoardDocument } from "../types";

export type ValueEdit = { path: (string | number)[] } & ({ value: unknown } | { prefix: number; suffix: number; insert: string });
export type WireBoard = BoardDocument | { base: string; edits: ValueEdit[] };

function invalid(): never {
  throw new Error("The course document table is invalid.");
}

function applyEdit(value: unknown, edit: ValueEdit, depth: number): unknown {
  if (depth === edit.path.length) {
    if ("value" in edit) return edit.value;
    const { prefix, suffix, insert } = edit;
    if (typeof value !== "string" || typeof insert !== "string" || !Number.isSafeInteger(prefix) ||
        !Number.isSafeInteger(suffix) || prefix < 0 || suffix < 0) return invalid();
    // Python uses Unicode code points. Most boards can use native UTF-16 slices directly.
    if (/[\uD800-\uDBFF]/.test(value)) {
      const points = Array.from(value);
      if (prefix + suffix > points.length) return invalid();
      return points.slice(0, prefix).join("") + insert + points.slice(points.length - suffix).join("");
    }
    if (prefix + suffix > value.length) return invalid();
    return value.slice(0, prefix) + insert + value.slice(value.length - suffix);
  }
  const key = edit.path[depth];
  if (Array.isArray(value)) {
    if (typeof key !== "number" || !Number.isSafeInteger(key) || key < 0 || key >= value.length) return invalid();
    const next = [...value];
    next[key] = applyEdit(value[key], edit, depth + 1);
    return next;
  }
  if (!value || typeof value !== "object" || typeof key !== "string" || !Object.hasOwn(value, key)) return invalid();
  const record = value as Record<string, unknown>;
  return { ...record, [key]: applyEdit(record[key], edit, depth + 1) };
}

export function restoreBoardTable(order: string[], table: Record<string, WireBoard>): Record<string, BoardDocument> {
  if (!Array.isArray(order) || order.length !== Object.keys(table).length) return invalid();
  const result: Record<string, BoardDocument> = Object.create(null);
  for (const key of order) {
    if (!/^[a-f0-9]{64}$/.test(key) || Object.hasOwn(result, key) || !Object.hasOwn(table, key)) return invalid();
    const item = table[key];
    if ("base" in item) {
      if (!Object.hasOwn(result, item.base) || !Array.isArray(item.edits)) return invalid();
      let board: unknown = result[item.base];
      for (const edit of item.edits) {
        if (!Array.isArray(edit.path)) return invalid();
        board = applyEdit(board, edit, 0);
      }
      result[key] = board as BoardDocument;
    } else {
      result[key] = item;
    }
  }
  return result;
}
