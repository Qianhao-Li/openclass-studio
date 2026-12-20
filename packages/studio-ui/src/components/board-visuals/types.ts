export type VisualProps = {
  spec: { title: string; engine: "mermaid" | "markmap" | "echarts" | "activity"; payload: unknown };
};

export function object(value: unknown): Record<string, unknown> {
  if (!value || Array.isArray(value) || typeof value !== "object")
    throw new Error("Expected an object");
  return value as Record<string, unknown>;
}
