"use client";

import { useSidebarOpen, type StudioSidebar } from "../../hooks/course-studio/use-studio-sidebar";
import clsx from "clsx";
import { ArrowLeft, ChevronDown, ChevronUp, PanelRight, X } from "lucide-react";
import { useEffect, type ReactNode } from "react";

import type { StudioUiBundle } from "../../lib/i18n/product-ui";

type CourseStudioPageShellProps = {
  texts: StudioUiBundle;
  workspaceTitle: string | null;
  mobile: boolean;
  topCollapsed: boolean;
  sidebar: StudioSidebar;
  error: string | null;
  tabs: ReactNode;
  accountMenu: ReactNode;
  selectionPopover?: ReactNode;
  children: ReactNode;
  onReturnHome: () => void;
  onTopCollapsedChange: (collapsed: boolean) => void;
  onRightSidebarOpenChange: (open: boolean) => void;
  onClearError: () => void;
};

let translationGuardUsers = 0;
let restoreTranslationGuard: (() => void) | null = null;

function installTranslationDomGuard(): () => void {
  const nativeRemoveChild = Node.prototype.removeChild;
  const nativeInsertBefore = Node.prototype.insertBefore;

  function isInsideStudio(node: Node): boolean {
    const root = document.querySelector("[data-openclass-studio-root]");
    return Boolean(root && (node === root || root.contains(node)));
  }

  Node.prototype.removeChild = function removeChild<T extends Node>(child: T): T {
    // Browser translation and page-assistant extensions may wrap React text
    // nodes in their own elements. React can then attempt to remove the old
    // child from its former parent. The child is already detached from that
    // parent, so treating the removal as complete is safe.
    if (child.parentNode !== this && isInsideStudio(this)) {
      return child;
    }
    return nativeRemoveChild.call(this, child) as T;
  };

  Node.prototype.insertBefore = function insertBefore<T extends Node>(newNode: T, referenceNode: Node | null): T {
    // If an extension moved the reference node, appending preserves React's
    // new node without throwing a NotFoundError during lesson switches.
    if (referenceNode && referenceNode.parentNode !== this && isInsideStudio(this)) {
      return nativeInsertBefore.call(this, newNode, null) as T;
    }
    return nativeInsertBefore.call(this, newNode, referenceNode) as T;
  };

  return () => {
    Node.prototype.removeChild = nativeRemoveChild;
    Node.prototype.insertBefore = nativeInsertBefore;
  };
}

export function CourseStudioPageShell({
  texts,
  workspaceTitle,
  mobile,
  topCollapsed,
  sidebar,
  error,
  tabs,
  accountMenu,
  selectionPopover,
  children,
  onReturnHome,
  onTopCollapsedChange,
  onRightSidebarOpenChange,
  onClearError,
}: CourseStudioPageShellProps) {
  const rightSidebarOpen = useSidebarOpen(sidebar);
  useEffect(() => {
    translationGuardUsers += 1;
    if (!restoreTranslationGuard) {
      restoreTranslationGuard = installTranslationDomGuard();
    }
    return () => {
      translationGuardUsers -= 1;
      if (translationGuardUsers === 0 && restoreTranslationGuard) {
        restoreTranslationGuard();
        restoreTranslationGuard = null;
      }
    };
  }, []);

  return (
    <main
      data-openclass-studio-root
      data-studio-mobile={mobile || undefined}
      className="flex h-dvh flex-col overflow-hidden bg-[#f8f6f0] text-[#1a1a1a]"
    >
      <div
        inert={topCollapsed}
        className={clsx(
          "relative z-[60] shrink-0 flex-col bg-white",
          mobile && topCollapsed ? "hidden" : "flex",
          !mobile && "motion-safe:transition-all duration-300",
          !mobile && topCollapsed && "-translate-y-full -mb-12"
        )}
      >
        <header className={clsx("flex items-center justify-between border-b border-gray-200", mobile ? "flex-wrap px-2" : "h-12 px-4")}>
          <div className={mobile ? "contents" : "flex min-w-0 flex-1 items-center gap-6 overflow-hidden"}>
            <div className={clsx("flex h-12 min-w-0 items-center gap-2", mobile ? "flex-1" : "max-w-[30%] shrink-0")}>
              <button
                type="button"
                onClick={onReturnHome}
                className="group flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-gray-600 transition-colors duration-150 hover:bg-gray-100 hover:text-gray-950 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gray-300"
                title={texts.returnHome}
                aria-label={texts.returnHome}
              >
                <ArrowLeft className="h-5 w-5 stroke-[1.8] transition-transform duration-150 group-hover:-translate-x-0.5" />
              </button>
              {workspaceTitle ? (
                <span data-testid="course-package-title" title={workspaceTitle} className="truncate text-[13px] font-semibold tracking-tight">
                  {workspaceTitle}
                </span>
              ) : null}
            </div>

            <div className={mobile ? "order-last w-full min-w-0" : "min-w-0 flex-1"}>{tabs}</div>
          </div>

          <div className="flex shrink-0 items-center gap-4">
            <div className="mr-12 flex items-center gap-1 border-l border-gray-200 pl-4">
              <button
                type="button"
                onClick={() => onRightSidebarOpenChange(!rightSidebarOpen)}
                aria-pressed={rightSidebarOpen}
                className={clsx(
                  "rounded-md border p-1.5 transition-colors",
                  rightSidebarOpen
                    ? "border-gray-200 bg-gray-100 text-gray-700 shadow-sm"
                    : "border-transparent bg-white text-gray-500 hover:border-gray-200 hover:bg-gray-50"
                )}
                title={rightSidebarOpen ? texts.collapseRightSidebar : texts.expandRightSidebar}
                aria-label={rightSidebarOpen ? texts.collapseRightSidebar : texts.expandRightSidebar}
              >
                <PanelRight className="h-4.5 w-4.5" />
              </button>
              <button
                type="button"
                onClick={() => onTopCollapsedChange(true)}
                aria-expanded={!topCollapsed}
                className={clsx(
                  "rounded-md border p-1.5 transition-colors",
                  !topCollapsed
                    ? "border-gray-200 bg-gray-100 text-gray-700 shadow-sm"
                    : "border-transparent bg-white text-gray-500 hover:border-gray-200 hover:bg-gray-50"
                )}
                title={texts.collapseTopToolbar}
                aria-label={texts.collapseTopToolbar}
              >
                <ChevronUp className="h-4.5 w-4.5" />
              </button>
            </div>
          </div>
        </header>
      </div>

      <div className={clsx("fixed right-3 top-1 z-[80]", mobile && topCollapsed && "hidden")}>
        {accountMenu}
      </div>

      <button
        type="button"
        tabIndex={topCollapsed ? 0 : -1}
        aria-expanded={false}
        aria-hidden={!topCollapsed}
        onClick={() => onTopCollapsedChange(false)}
        className={clsx(
          "z-[70] w-16 shrink-0 items-center justify-center rounded-b-lg border border-t-0 border-gray-200 bg-white text-gray-500 shadow-sm hover:bg-gray-50 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-gray-500",
          mobile ? (topCollapsed ? "mx-auto flex h-7" : "hidden") : [
            "fixed left-1/2 top-0 flex h-4 -translate-x-1/2 transition-all hover:h-5",
            !topCollapsed && "pointer-events-none opacity-0",
          ]
        )}
        title={texts.expandTopToolbar}
        aria-label={texts.expandTopToolbar}
      >
        <ChevronDown className={mobile ? "size-4" : "size-3"} aria-hidden />
      </button>

      {error ? (
        <div
          role="alert"
          className="mx-4 mt-3 flex items-start gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700 md:mx-6"
        >
          <span className="min-w-0 flex-1">{error}</span>
          <button
            type="button"
            onClick={onClearError}
            aria-label={texts.closeErrorAria}
            title={texts.closeErrorTitle}
            className="-mr-1 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md text-rose-500 transition-colors hover:bg-rose-100 hover:text-rose-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      ) : null}

      {selectionPopover}
      {children}
    </main>
  );
}
