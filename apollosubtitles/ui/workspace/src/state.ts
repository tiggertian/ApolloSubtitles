import type { Job, Proposal, Snapshot } from "./types";

export type NoticeKind = "ok" | "error" | "info";

export interface Notice {
  text: string;
  kind: NoticeKind;
  retry?: () => void;
}

export interface WorkspaceState {
  snapshot: Snapshot | null;
  loading: boolean;
  error: string | null;
  selectedTrackId: string | null;
  selectedCueId: string | null;
  currentTimeMs: number;
  seekTargetMs: number | null;
  seekNonce: number;
  busy: string | null;
  job: Job | null;
  jobLogOpen: boolean;
  notice: Notice | null;
  proposals: Proposal[] | null;
  exported: { files: string[]; outdir: string } | null;
  booted: boolean;
}

type Listener = (state: WorkspaceState) => void;

class Store {
  state: WorkspaceState = {
    snapshot: null,
    loading: true,
    error: null,
    selectedTrackId: null,
    selectedCueId: null,
    currentTimeMs: 0,
    seekTargetMs: null,
    seekNonce: 0,
    busy: null,
    job: null,
    jobLogOpen: false,
    notice: null,
    proposals: null,
    exported: null,
    booted: false,
  };
  private listeners = new Set<Listener>();

  get(): WorkspaceState {
    return this.state;
  }

  set(patch: Partial<WorkspaceState>): void {
    this.state = { ...this.state, ...patch };
    this.emit();
  }

  subscribe(listener: Listener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  emit(): void {
    for (const listener of this.listeners) listener(this.state);
  }
}

export const store = new Store();

export function setSnapshot(snapshot: Snapshot, options: { keepNotice?: boolean } = {}): void {
  const state = store.get();
  const project = snapshot.project;
  let selectedTrackId = state.selectedTrackId;
  let selectedCueId = state.selectedCueId;
  if (project) {
    const tracks = project.tracks;
    if (!selectedTrackId || !tracks.some((t) => t.id === selectedTrackId)) {
      const primary = tracks.find((t) => t.role === "primary") ?? tracks[0] ?? null;
      selectedTrackId = primary ? primary.id : null;
      selectedCueId = null;
    }
    if (selectedTrackId) {
      const track = tracks.find((t) => t.id === selectedTrackId);
      if (selectedCueId && !(track?.cues.some((c) => c.id === selectedCueId))) {
        selectedCueId = null;
      }
    }
  } else {
    selectedTrackId = null;
    selectedCueId = null;
  }
  const notice = options.keepNotice ? state.notice : snapshot.job?.running ? state.notice : state.notice;
  store.set({
    snapshot,
    loading: false,
    error: null,
    selectedTrackId,
    selectedCueId,
    job: snapshot.job ?? state.job,
    notice,
    proposals: snapshot.proposal_count === null ? state.proposals : state.proposals,
  });
}

export function findSelectedCue(state: WorkspaceState) {
  const project = state.snapshot?.project;
  if (!project || !state.selectedTrackId || !state.selectedCueId) return null;
  const track = project.tracks.find((t) => t.id === state.selectedTrackId);
  if (!track) return null;
  const index = track.cues.findIndex((c) => c.id === state.selectedCueId);
  if (index < 0) return null;
  return { track, cue: track.cues[index], index };
}
