import type { Spec } from "@json-render/core";
import type { Kind } from "./catalog";

export type Example = { id: string; name: string; description: string; spec: Spec };
export type Language = "zh" | "en" | "fr";
export type Translation = (zh: string, en: string, fr: string) => string;
export const translateFor =
  (language: Language): Translation =>
  (zh, en, fr) =>
    language === "zh" ? zh : language === "fr" ? fr : en;
export const item = (name: string) => ({ $item: name });
export const read = (name: string) => ({ $state: "/" + name });
export const bind = (name: string) => ({ $bindState: "/" + name });
export const eq = (name: string, eq: string | boolean | number) => ({ $state: "/" + name, eq });
export const repeat = (name: string) => ({ statePath: "/" + name, key: "id" });
export function part(
  kind: Kind,
  props: Record<string, unknown> = {},
  children: string[] = [],
  options: Partial<Pick<Spec["elements"][string], "repeat" | "visible">> = {},
) {
  return { type: "OC" + kind, props, children, ...options };
}
export const title = (text: string) => part("Heading", { text });
export const note = (text: string) => part("Note", { text });
export const stack = (children: string[], gap = 11) => part("Stack", { gap }, children);
export const row = (children: string[]) => part("Row", { spread: true, wrap: true }, children);
export function example(
  id: string,
  name: string,
  description: string,
  state: Record<string, unknown>,
  elements: Spec["elements"],
): Example {
  return { id, name, description, spec: { root: "root", state, elements } };
}
