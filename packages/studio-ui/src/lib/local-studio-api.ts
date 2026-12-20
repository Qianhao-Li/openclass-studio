import { api } from "./api";

export type LocalStudioBootstrap = {
  mode: "local";
  principal: { id: string; kind: "local"; capabilities: string[] };
  capabilities: { courses: boolean; personal_models: boolean; platform_connected: boolean; cloud_enhancement: boolean };
};

export type DeletedLocalCourse = {
  id: string;
  kind: "lesson" | "package";
  title: string;
  lesson_count: number;
  deleted_at: string;
  expires_at: string;
  revision: string;
  target_revision: string;
};

export type DeletedLocalCourses = { retention_days: number; items: DeletedLocalCourse[] };

const deletedPath = "/api/account/recently-deleted";

export const localStudio = {
  recentlyDeleted: () => api.request<DeletedLocalCourses>(deletedPath),
  restoreCourse: (item: DeletedLocalCourse) =>
    api.request<{ package_id: string; lesson_id: string | null }>(`${deletedPath}/${encodeURIComponent(item.id)}/restore`, {
      method: "POST",
      body: JSON.stringify({ expected_revision: item.revision, expected_target_revision: item.target_revision }),
    }),
  preferences: () => api.request<{ principal_id: string; revision: number; settings: Record<string, unknown> }>("/api/workbench/v1/preferences"),
};
