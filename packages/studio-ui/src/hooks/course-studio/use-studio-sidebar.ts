import { useSyncExternalStore } from "react";

export type SidebarTab = "history" | "models" | "sources" | "voice" | "geometry";
type Snapshot = { open: boolean; tab: SidebarTab };

// One instance per workbench. The course, chat and lesson tabs don't depend on
// which tool is selected. Subscribe only the header, layout and tools themselves.
export function createStudioSidebar(open: boolean) {
  let state: Snapshot = { open, tab: "history" };
  const listeners = new Set<() => void>();
  let sequence = 0;
  function show(open: boolean, tab = state.tab) {
    sequence++;
    if (open === state.open && tab === state.tab) return;
    state = { open, tab };
    listeners.forEach(listener => listener());
  }
  return {
    get: () => state,
    isOpen: () => state.open,
    historyVisible: () => state.open && state.tab === "history",
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    show,
    async change(open: boolean, tab: SidebarTab, pause: () => Promise<boolean>) {
      const request = ++sequence;
      if (open === state.open && tab === state.tab) return;
      if (state.open && (!open || tab !== "history") && !await pause()) return;
      if (sequence === request) show(open, tab);
    },
  };
}
export type StudioSidebar = ReturnType<typeof createStudioSidebar>;

export function useSidebarOpen(sidebar: StudioSidebar) {
  return useSyncExternalStore(sidebar.subscribe, sidebar.isOpen, sidebar.isOpen);
}
