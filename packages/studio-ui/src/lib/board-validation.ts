import type { BoardDocument } from "../types";

export type BoardReviewIssue = {
  code: string;
  detail: string;
  excerpt: string;
  block: number | null;
  block_id: string | null;
  source_line: number | null;
};

export type BoardValidationFailure = {
  code: "board_validation_failed";
  message: string;
  draft: BoardDocument;
  issues: BoardReviewIssue[];
};

export function boardValidationFailure(value: unknown): BoardValidationFailure | null {
  if (!value || typeof value !== "object") return null;
  const payload = value as Partial<BoardValidationFailure>;
  if (payload.code !== "board_validation_failed" || typeof payload.message !== "string" ||
      !payload.draft || typeof payload.draft.id !== "string" || !Array.isArray(payload.issues)) return null;
  return payload as BoardValidationFailure;
}

export class BoardValidationRequestError extends Error {
  constructor(public readonly failure: BoardValidationFailure) {
    super(failure.message);
    this.name = "BoardValidationRequestError";
  }
}
