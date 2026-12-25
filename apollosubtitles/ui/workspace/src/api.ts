import type {
  BrowseResult, Job, OperationResult, Proposal, Snapshot,
} from "./types";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

const TOKEN = window.APOLLOSUBTITLES_TOKEN;

async function request<T>(path: string, options: { method?: string; body?: unknown } = {}): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = {};
  const init: RequestInit = { method, headers };
  if (method !== "GET") {
    headers["Content-Type"] = "application/json";
    headers["X-ApolloSubtitles-Token"] = TOKEN;
  }
  if (options.body !== undefined) init.body = JSON.stringify(options.body);
  const response = await fetch(path, init);
  let data: Record<string, unknown> = {};
  try {
    data = await response.json();
  } catch {
    data = {};
  }
  if (!response.ok) {
    const message = typeof data.error === "string" ? data.error : `${response.status} ${response.statusText}`;
    throw new ApiError(message, response.status);
  }
  return data as unknown as T;
}

export const api = {
  getProject: () => request<Snapshot>("/api/project"),
  newProject: (media_path = "", name = "") =>
    request<Snapshot>("/api/project/new", { method: "POST", body: { media_path, name } }),
  openProject: (path: string) =>
    request<Snapshot>("/api/project/open", { method: "POST", body: { path } }),
  saveProject: (path?: string) =>
    request<Snapshot>("/api/project/save", { method: "POST", body: path ? { path } : {} }),
  reloadProject: () => request<Snapshot>("/api/project/reload", { method: "POST", body: {} }),
  closeProject: () => request<Snapshot>("/api/project/close", { method: "POST", body: {} }),
  operation: (operation: Record<string, unknown>, label?: string, coalesce_key?: string) =>
    request<OperationResult>("/api/project/operations", {
      method: "POST",
      body: { operation, label, coalesce_key },
    }),
  undo: () => request<Snapshot>("/api/project/undo", { method: "POST", body: {} }),
  redo: () => request<Snapshot>("/api/project/redo", { method: "POST", body: {} }),
  addTrack: (payload: { language?: string; role?: string; name?: string }) =>
    request<Snapshot>("/api/project/tracks", { method: "POST", body: payload }),
  importSubtitles: (path: string, language?: string, role?: string) =>
    request<Snapshot>("/api/project/import", {
      method: "POST",
      body: { path, language, role },
    }),
  exportProject: (payload: {
    outdir: string;
    formats: string[];
    mode?: string;
    track_id?: string;
    include_report?: boolean;
  }) => request<Snapshot>("/api/project/export", { method: "POST", body: payload }),
  transcribe: (payload: {
    engine?: string;
    model?: string;
    lang?: string;
    force?: boolean;
    transcript_path?: string;
  }) => request<Snapshot>("/api/project/transcribe", { method: "POST", body: payload }),
  job: () => request<{ job: Job; snapshot: Snapshot }>("/api/project/job"),
  proposals: (payload: {
    transcript_path?: string;
    preset?: string;
    language?: string;
    options?: Record<string, number>;
  }) => request<Snapshot & { proposals: Proposal[]; issues: Array<{ cue_index: number; code: string; label: string }> }>(
    "/api/project/proposals",
    { method: "POST", body: payload },
  ),
  applyProposals: (payload: {
    proposals?: Proposal[];
    track_id?: string;
    language?: string;
    role?: string;
    range?: { start_ms: number; end_ms: number };
    source?: string;
  }) => request<OperationResult>("/api/project/proposals/apply", { method: "POST", body: payload }),
  browse: (path = "", kind = "") => {
    const params = new URLSearchParams();
    if (path) params.set("path", path);
    if (kind) params.set("kind", kind);
    const qs = params.toString();
    return request<BrowseResult>(`/api/browse${qs ? `?${qs}` : ""}`);
  },
};
