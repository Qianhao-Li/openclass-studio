import { restoreBoardTable, type WireBoard } from "./course-document-delta";
import type { BoardDocument, CoursePackage } from "../types";
import type { EncodedHistoryDocuments } from "../types/history-edit";

const HASH = /^[a-f0-9]{64}$/;
const REF = "$history_document_ref";
const record = (value: unknown): value is Record<string, unknown> => Boolean(value && typeof value === "object" && !Array.isArray(value));

function isDocument(value: unknown): value is BoardDocument {
  return record(value) && typeof value.id === "string" && typeof value.title === "string"
    && typeof value.content_text === "string" && typeof value.content_html === "string"
    && record(value.content_json) && record(value.page_settings);
}

export function documentReader(documents: Record<string, BoardDocument>) {
  if (!record(documents) || Object.entries(documents).some(([hash, document]) => !HASH.test(hash) || !isDocument(document))) {
    throw new Error("The course document table is invalid.");
  }
  function expandDocument(value: unknown): BoardDocument {
    if (isDocument(value)) return value;
    const hash = record(value) ? value[REF] : null;
    if (!record(value) || Object.keys(value).length !== 1 || typeof hash !== "string" || !Object.hasOwn(documents, hash)) {
      throw new Error("A course snapshot is missing or invalid.");
    }
    return documents[hash];
  }
  function expandDocuments(value: unknown) {
    if (!record(value)) throw new Error("The course snapshot map is invalid.");
    return Object.fromEntries(Object.entries(value).map(([key, document]) => [key, expandDocument(document)]));
  }
  return { expandDocument, expandDocuments };
}

export function expandCourse(course: EncodedHistoryDocuments<CoursePackage>, reader: ReturnType<typeof documentReader>): CoursePackage {
  const { expandDocument, expandDocuments } = reader;
  return { ...course, lessons: course.lessons.map((lesson) => ({ ...lesson,
    board_document: expandDocument(lesson.board_document),
    history_graph: { ...lesson.history_graph,
      commits: lesson.history_graph.commits.map((commit) => ({ ...commit, snapshot: expandDocument(commit.snapshot) })),
      branches: Object.fromEntries(Object.entries(lesson.history_graph.branches).map(([name, branch]) => [name, { ...branch,
        ...(branch.replay_documents ? { replay_documents: expandDocuments(branch.replay_documents) } : {}),
      }])),
    },
  })) } as CoursePackage;
}

export type CourseViewTransport = CoursePackage | {
  document_table: Record<string, WireBoard>;
  document_order: string[];
  course_package: EncodedHistoryDocuments<CoursePackage>;
};

export function decodeCourseView(wire: CourseViewTransport): CoursePackage {
  if (!("document_table" in wire)) return wire;
  const course = expandCourse(wire.course_package, documentReader(restoreBoardTable(wire.document_order, wire.document_table)));
  return course;
}
