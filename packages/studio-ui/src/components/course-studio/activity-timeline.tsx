import { useMemo, type ReactNode } from "react";
import clsx from "clsx";
import {
  BookOpen, Calculator, ChevronRight, CircleAlert, CircleStop, FileCheck2, FileSearch,
  Globe, ImageIcon, ListChecks, ListTree, MessageSquareText, PenLine, RefreshCw,
  ScanText, Sparkles, SquareTerminal, Wrench, type LucideIcon,
} from "lucide-react";
import type { AgentActivityEvent } from "../../types";
import styles from "./activity-timeline.module.css";

const labels = {
  "thinking": "Thinking",
  "thought": "Considered the question",
  "working": "Working",
  "preparing": "Preparing a reply",
  "replying": "Writing a reply",
  "reply": "Prepared a reply",
  "understanding": "Understanding your question",
  "question": "Reviewed the question",
  "writing": "Writing on the board",
  "board": "Drafted board content",
  "readingBoard": "Read the board",
  "lesson": "Consulted the lesson",
  "context": "Reviewed learning progress",
  "calculate": "Checked a calculation",
  "search": "Searching the web",
  "searched": "Searched the web",
  "web": "Web search",
  "sources": "Source search",
  "read": "Read the original",
  "image": "View original page",
  "illustrate": "Create an illustration",
  "command": "Run command",
  "plan": "Plan the work",
  "review": "Check the result",
  "checking": "Checking the result",
  "retry": "Reconnecting",
  "reconnect": "Reconnect",
  "tool": "Use a tool",
  "processing": "Process source",
  "sourceLog": "Source activity",
  "catalog": "Check catalog",
  "locate": "Locate the contents pages",
  "outline": "Organize catalog entries",
  "mapping": "Verify chapter ranges",
  "pages": "Verify page numbers",
  "save": "Save catalog",
  "index": "Prepare enhanced search",
  "failed": "Incomplete",
  "stopped": "Stopped",
  "skipped": "Skipped",
  "details": "View activity",
  "issues": "Some steps incomplete",
  "pdf": "PDF p. {pages}"
};

function t(key: keyof typeof labels, values?: { pages: string }) {
  return labels[key].replace("{pages}", values?.pages ?? "");
}

const icons = {
  thought: Sparkles, question: MessageSquareText, reply: PenLine, board: PenLine, readingBoard: BookOpen,
  lesson: BookOpen, context: ListChecks, calculate: Calculator, web: Globe, sources: FileSearch,
  read: BookOpen, image: ScanText, illustrate: ImageIcon, command: SquareTerminal, plan: ListChecks,
  review: FileCheck2, reconnect: RefreshCw, tool: Wrench, processing: FileSearch, catalog: ListTree,
  locate: FileSearch, outline: ListTree, mapping: FileCheck2, pages: ScanText, save: FileCheck2, index: FileSearch,
};
type Action = keyof typeof icons;

// Only use public event categories and locations. Diagnostic payloads can include
// raw output, model counters, tool arguments and local paths.
const actions = new Map<string, Action>();
function register(action: Action, ...types: string[]) {
  for (const type of types) actions.set(type, action);
}
register("thought", "reasoning", "model_runtime", "structured_model_step", "contextCompaction");
register("question", "turn_router");
register("reply", "model_output", "chatbot", "chat", "deliver", "deliver_candidate", "commentary", "report_course");
register("board", "board_generation", "fileChange", "board_writer", "board_manager", "write", "edit", "format_text", "apply_patch", "apply_patches", "nodes");
register("readingBoard", "read_board", "inspect_draft");
register("lesson", "inspect_lesson", "inspect_course", "read_passage", "read_passages");
register("context", "study_context");
register("web", "web_search", "webSearch");
register("sources", "find_sources", "list_sources", "search_sources", "find_passages", "inspect_dependencies");
register("read", "read_source", "read_pages", "read_sources", "read_source_content", "pdf_text", "google_read", "catalog_original");
register("image", "pdf_page_image", "imageView");
register("illustrate", "imageGeneration", "illustrate");
register("calculate", "calculate");
register("command", "commandExecution", "bash");
register("plan", "plan", "teaching_task", "catalog_plan", "plan_directory_fragments");
register("review", "structured_validation", "check_draft");
register("processing", "prepare_original", "source_info", "pi_process");
register("reconnect", "model_retry", "waiting_retry");
register("locate", "discover_directory", "get_source_catalog", "google_structure");
register("outline", "organize_body", "transcribe_directory_unit", "transcribe_directory_fragment", "record_directory_headings", "record_body_headings", "catalog_capture");
register("mapping", "map_chapter", "verify_chapter_scope", "record_pdf_chapter_boundaries");
register("pages", "set_pdf_pagination", "catalog_pagination", "review_page_labels", "calibrate_pdf");
register("save", "publish_bulk_mapping", "catalog_apply", "write_catalog", "catalog_checkpoint");
register("catalog", "source_refinement_step", "source_refinement_stop", "sourceCatalogProgress", "catalog_validate",
  "google_catalog", "google_review", "review_directory_unit", "review_seeded_directory_unit", "verify_directory_page");
register("index", "googleSourceProgress");

const activeLabels = {
  thought: "thinking", question: "understanding", web: "search", reply: "replying",
  board: "writing", review: "checking", reconnect: "retry",
} as const;

function describe(event: AgentActivityEvent, source: boolean) {
  const m = event.metadata;
  const action = [m.tool, m.tool_name, m.logical_role, m.phase, m.kind]
    .map(key => typeof key === "string" ? actions.get(key) : undefined)
    .find(Boolean) ?? (source ? "processing" : "tool");
  const range = m.source_range as { kind?: string; start?: number; end?: number } | undefined;
  const pages = range?.kind === "pdf_pages" && range.start && Number.isSafeInteger(range.start) && range.start > 0
    ? range.end && Number.isSafeInteger(range.end) && range.end > range.start ? `${range.start}–${range.end}` : String(range.start)
    : "";
  const query = action === "web" && typeof m.query === "string" ? m.query.trim() : "";
  const problem = event.status === "failed" || event.status === "blocked" || m.ok === false || m.is_error === true;
  const issue = problem ? "failed" : event.status === "cancelled" ? "stopped" : event.status === "skipped" ? "skipped" : null;
  const running = !issue && (event.status === "pending" || event.status === "running");
  return { id: event.id, action, pages, query, issue, running } as const;
}

function stepsFor(events: AgentActivityEvent[], source: boolean) {
  // Preserve first appearance while replacing a running snapshot by its result.
  const unique = new Map(events.map(event => [event.id, event]));
  const rows: ReturnType<typeof describe>[] = [];
  for (const event of unique.values()) {
    const step = describe(event, source);
    const last = rows.at(-1);
    if (last && !last.issue && !step.issue && last.action === step.action &&
        last.pages === step.pages && last.query === step.query) rows.pop();
    rows.push(step);
  }
  return rows;
}

type Props = {
  events: AgentActivityEvent[];
  active?: boolean;
  label?: string;
  source?: boolean;
  icon?: LucideIcon;
  extra?: ReactNode;
  children?: ReactNode;
  testId?: string;
  className?: string;
};

export function ActivityTimeline({ events, active = false, source = false, label, icon, extra, children, testId, className }: Props) {
  const rows = useMemo(() => stepsFor(events, source), [events, source]);
  const current = active ? rows.findLast(row => row.running) : undefined;
  const hasIssues = rows.some(row => row.issue);
  const currentLabel = current && current.action in activeLabels
    ? activeLabels[current.action as keyof typeof activeLabels] : current?.action;
  const title = label === "Preparing reply" ? t("preparing") : label || (active
    ? t(currentLabel ?? "working")
    : t(hasIssues ? "issues" : source ? "sourceLog" : "details"));
  const Icon = icon ?? (current ? icons[current.action] : active ? Sparkles : hasIssues ? CircleAlert : ListChecks);
  const expandable = Boolean(rows.length || children);
  const summary = <>
    <Icon size={15} aria-hidden="true" />
    <span aria-live="polite" className={active ? styles.shimmer : undefined}>{title}</span>
    {expandable && <ChevronRight size={14} aria-hidden="true" className={styles.arrow} />}
    {extra && <span className={styles.aux}>{extra}</span>}
  </>;
  const classes = clsx(styles.timeline, source && styles.compact, className);
  if (!expandable) return active ? <div className={classes}><div className={styles.summary}>{summary}</div></div> : null;

  return <details data-activity="" data-testid={testId} className={classes}
    onToggle={({ currentTarget, target }) => {
      // The chat composer can leave only a few lines above the fold on phones.
      if (currentTarget === target && currentTarget.open) currentTarget.scrollIntoView({ block: "nearest" });
    }}>
    <summary className={styles.summary}>{summary}</summary>
    <div className={styles.body}>
      {rows.length > 0 && <ol className={clsx(styles.steps, "custom-scrollbar")}>
        {rows.map(row => {
          const StepIcon = row.issue === "failed" ? CircleAlert : row.issue ? CircleStop : icons[row.action];
          const text = row.action === "web" && !row.issue && !row.running ? t("searched") : t(row.action);
          return <li key={row.id} className={clsx(styles.step, row.issue && styles.problem, row === current && styles.current)}>
            <StepIcon size={14} aria-hidden="true" />
            <span>{text}{row.pages && ` · ${t("pdf", { pages: row.pages })}`}{row.query && ` · ${row.query}`}{row.issue && ` · ${t(row.issue)}`}</span>
          </li>;
        })}
      </ol>}
      {children && <div className={styles.note}>{children}</div>}
    </div>
  </details>;
}
