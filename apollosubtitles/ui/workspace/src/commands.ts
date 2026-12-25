import { api, ApiError } from "./api";
import { findSelectedCue, setSnapshot, store, type NoticeKind } from "./state";
import type { Cue, OperationResult, Proposal, Snapshot, Track } from "./types";
import { sleep } from "./utils";

let noticeTimer: number | null = null;

export function notify(text: string, kind: NoticeKind = "info", retry?: () => void): void {
  store.set({ notice: { text, kind, retry } });
  if (noticeTimer !== null) window.clearTimeout(noticeTimer);
  if (kind !== "error") {
    noticeTimer = window.setTimeout(() => {
      const current = store.get().notice;
      if (current && current.text === text) store.set({ notice: null });
    }, 5000);
  }
}

export function dismissNotice(): void {
  if (noticeTimer !== null) window.clearTimeout(noticeTimer);
  store.set({ notice: null });
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return String(error);
}

function notifyError(error: unknown, retry?: () => void): void {
  notify(errorMessage(error), "error", retry);
}

async function withBusy<T>(
  label: string,
  fn: () => Promise<T>,
  options: { retry?: () => void; notifyError?: boolean } = {},
): Promise<T | null> {
  store.set({ busy: label });
  try {
    return await fn();
  } catch (error) {
    if (options.notifyError !== false) notifyError(error, options.retry);
    return null;
  } finally {
    store.set({ busy: null });
  }
}

export async function refreshProject(): Promise<void> {
  store.set({ loading: true, error: null });
  try {
    const snapshot = await api.getProject();
    setSnapshot(snapshot);
    store.set({ booted: true });
  } catch (error) {
    store.set({ loading: false, error: errorMessage(error), booted: true });
  }
}

export async function newProject(mediaPath = ""): Promise<void> {
  await withBusy("Creating project", async () => {
    const snapshot = await api.newProject(mediaPath);
    setSnapshot(snapshot);
    store.set({ proposals: null, exported: null });
    notify(mediaPath ? "Project created from media." : "Empty project created.", "ok");
  }, { retry: () => void newProject(mediaPath) });
}

export async function setMedia(path: string): Promise<void> {
  await performOperation({ type: "set_media", path, probe: true }, "Choose media");
}

export async function openProject(path: string): Promise<boolean> {
  const result = await withBusy("Opening project", async () => {
    const snapshot = await api.openProject(path);
    setSnapshot(snapshot);
    store.set({ proposals: null, exported: null, job: snapshot.job ?? null });
    notify(`Opened ${path.split(/[\\/]/).pop()}.`, "ok");
    return true;
  }, { retry: () => void openProject(path) });
  return result === true;
}

export async function saveProject(path?: string): Promise<boolean> {
  const result = await withBusy("Saving project", async () => {
    const snapshot = await api.saveProject(path);
    setSnapshot(snapshot);
    notify("Project saved.", "ok");
    return true;
  }, { retry: () => void saveProject(path) });
  return result === true;
}

export async function reloadProject(): Promise<void> {
  await withBusy("Reloading project", async () => {
    const snapshot = await api.reloadProject();
    setSnapshot(snapshot);
    notify("Project reloaded from disk.", "ok");
  }, { retry: () => void reloadProject() });
}

export async function undo(): Promise<void> {
  if (!store.get().snapshot?.can_undo) return;
  await withBusy("Undo", async () => {
    const snapshot = await api.undo();
    setSnapshot(snapshot);
  }, { retry: () => void undo() });
}

export async function redo(): Promise<void> {
  if (!store.get().snapshot?.can_redo) return;
  await withBusy("Redo", async () => {
    const snapshot = await api.redo();
    setSnapshot(snapshot);
  }, { retry: () => void redo() });
}

export async function performOperation(
  operation: Record<string, unknown>,
  label?: string,
  options: { notify?: string; silent?: boolean } = {},
): Promise<OperationResult | null> {
  const fn = async () => {
    const result = await api.operation(operation, label);
    setSnapshot(result);
    if (options.notify) notify(options.notify, "ok");
    return result;
  };
  if (options.silent) {
    try {
      return await fn();
    } catch (error) {
      notifyError(error);
      return null;
    }
  }
  return withBusy(label ?? "Updating project", fn, { retry: () => void performOperation(operation, label, options) });
}

let autosaveRefreshTimer: number | null = null;

function scheduleAutosaveRefresh(attempt = 0): void {
  if (autosaveRefreshTimer !== null) window.clearTimeout(autosaveRefreshTimer);
  autosaveRefreshTimer = window.setTimeout(async () => {
    autosaveRefreshTimer = null;
    try {
      const snapshot = await api.getProject();
      setSnapshot(snapshot);
      if (snapshot.dirty && !snapshot.conflict && attempt < 4) {
        scheduleAutosaveRefresh(attempt + 1);
      }
    } catch {
      // A transient poll failure is harmless; the next action refreshes state.
    }
  }, 550);
}

export async function updateCueText(trackId: string, cueId: string, text: string): Promise<boolean> {
  const state = store.get();
  const project = state.snapshot?.project;
  const track = project?.tracks.find((t) => t.id === trackId);
  const cue = track?.cues.find((c) => c.id === cueId);
  if (cue && cue.text === text) return true;
  if (!text.trim()) {
    notify("Cue text cannot be empty. Delete the cue instead.", "error");
    return false;
  }
  try {
    const result = await api.operation({
      type: "update_cue",
      track_id: trackId,
      cue_id: cueId,
      patch: { text },
    }, "Edit text");
    setSnapshot(result);
    if (result.path) scheduleAutosaveRefresh();
    return true;
  } catch (error) {
    notifyError(error);
    return false;
  }
}

export async function updateCueTiming(
  trackId: string,
  cueId: string,
  startMs: number,
  endMs: number,
): Promise<boolean> {
  try {
    const result = await api.operation({
      type: "update_cue",
      track_id: trackId,
      cue_id: cueId,
      patch: { start_ms: startMs, end_ms: endMs },
    }, "Edit timing");
    setSnapshot(result);
    return true;
  } catch (error) {
    notifyError(error);
    return false;
  }
}

export function selectCue(trackId: string, cueId: string | null, seek = false): void {
  const state = store.get();
  const project = state.snapshot?.project;
  if (!project) return;
  const track = project.tracks.find((t) => t.id === trackId);
  const cue = cueId ? track?.cues.find((c) => c.id === cueId) ?? null : null;
  store.set({ selectedTrackId: trackId, selectedCueId: cue ? cue.id : null });
  if (seek && cue) seekTo(cue.start_ms);
}

export function seekTo(ms: number): void {
  const state = store.get();
  const target = Math.max(0, Math.round(ms));
  store.set({
    currentTimeMs: target,
    seekTargetMs: target,
    seekNonce: state.seekNonce + 1,
  });
}

export function setCurrentTime(ms: number): void {
  store.set({ currentTimeMs: Math.max(0, Math.round(ms)) });
}

export function selectTrack(trackId: string): void {
  const state = store.get();
  const project = state.snapshot?.project;
  const track = project?.tracks.find((t) => t.id === trackId);
  if (!track) return;
  const keep = track.cues.some((c) => c.id === state.selectedCueId);
  store.set({
    selectedTrackId: trackId,
    selectedCueId: keep ? state.selectedCueId : null,
  });
}

export async function nudgeSelected(deltaMs: number): Promise<void> {
  const state = store.get();
  const selected = findSelectedCue(state);
  if (!selected) return;
  await performOperation({
    type: "shift_cues",
    track_id: selected.track.id,
    cue_ids: [selected.cue.id],
    delta_ms: deltaMs,
  }, "Shift cue");
}

export async function nudgeSelection(deltaMs: number): Promise<void> {
  await nudgeSelected(deltaMs);
}

export async function splitSelected(atMs?: number): Promise<void> {
  const state = store.get();
  const selected = findSelectedCue(state);
  if (!selected) return;
  const time = atMs ?? state.currentTimeMs;
  let splitAt = time;
  if (!(splitAt > selected.cue.start_ms && splitAt < selected.cue.end_ms)) {
    splitAt = Math.round((selected.cue.start_ms + selected.cue.end_ms) / 2);
  }
  await performOperation({
    type: "split_cue",
    track_id: selected.track.id,
    cue_id: selected.cue.id,
    at_ms: splitAt,
  }, "Split cue");
}

export async function mergeSelectedWithNext(): Promise<void> {
  const state = store.get();
  const selected = findSelectedCue(state);
  if (!selected) return;
  const next = selected.track.cues[selected.index + 1];
  if (!next) {
    notify("There is no next cue to merge.", "info");
    return;
  }
  const result = await performOperation({
    type: "merge_cues",
    track_id: selected.track.id,
    cue_ids: [selected.cue.id, next.id],
  }, "Merge cues");
  if (result) store.set({ selectedTrackId: selected.track.id, selectedCueId: selected.cue.id });
}

export async function deleteSelected(): Promise<void> {
  const state = store.get();
  const selected = findSelectedCue(state);
  if (!selected) return;
  const neighbour = selected.track.cues[selected.index + 1] ?? selected.track.cues[selected.index - 1] ?? null;
  const result = await performOperation({
    type: "delete_cues",
    track_id: selected.track.id,
    cue_ids: [selected.cue.id],
  }, "Delete cue");
  if (result) store.set({ selectedTrackId: selected.track.id, selectedCueId: neighbour ? neighbour.id : null });
}

function findGap(track: Track, projectDuration: number | null, playhead: number): { start: number; end: number } | null {
  const cues = track.cues;
  const gaps: Array<{ start: number; end: number }> = [];
  const first = cues[0];
  if (first && first.start_ms >= 400) gaps.push({ start: 0, end: first.start_ms });
  for (let i = 0; i < cues.length - 1; i += 1) {
    if (cues[i + 1].start_ms - cues[i].end_ms >= 400) {
      gaps.push({ start: cues[i].end_ms, end: cues[i + 1].start_ms });
    }
  }
  const last = cues[cues.length - 1];
  if (!last) {
    const end = projectDuration && projectDuration > 400 ? projectDuration : playhead + 4000;
    if (end >= 400) gaps.push({ start: 0, end });
  } else if (!projectDuration || projectDuration - last.end_ms >= 400) {
    gaps.push({ start: last.end_ms, end: projectDuration ?? last.end_ms + 4000 });
  }
  if (!gaps.length) return null;
  const containing = gaps.find((g) => playhead >= g.start && playhead <= g.end);
  if (containing) return containing;
  return gaps.reduce((best, gap) => {
    const dist = Math.min(Math.abs(playhead - gap.start), Math.abs(playhead - gap.end));
    const bestDist = Math.min(Math.abs(playhead - best.start), Math.abs(playhead - best.end));
    return dist < bestDist ? gap : best;
  }, gaps[0]);
}

export async function insertCueAtPlayhead(): Promise<void> {
  const state = store.get();
  const project = state.snapshot?.project;
  if (!project) return;
  const track = project.tracks.find((t) => t.id === state.selectedTrackId) ?? project.tracks[0];
  if (!track) {
    notify("Add a caption track first.", "info");
    return;
  }
  const duration = project.media.duration_ms ?? null;
  const gap = findGap(track, duration, state.currentTimeMs);
  if (!gap) {
    notify("No room for a new cue at the playhead. Delete, shift or shorten a cue first.", "info");
    return;
  }
  const start = Math.round(Math.max(gap.start, Math.min(state.currentTimeMs, gap.end - 100)));
  const wantedEnd = Math.min(start + 2000, gap.end);
  const end = Math.max(start + 100, wantedEnd);
  const result = await performOperation({
    type: "insert_cue",
    track_id: track.id,
    start_ms: start,
    end_ms: end,
    text: "New caption",
  }, "Add cue");
  if (result) {
    const resultData = result.result as { cue_id?: string } | undefined;
    if (resultData?.cue_id) {
      store.set({ selectedTrackId: track.id, selectedCueId: resultData.cue_id });
      seekTo(start);
    }
  }
}

export async function addTrack(language: string, role: string, name: string): Promise<void> {
  const result = await withBusy("Adding track", async () => {
    const snapshot = await api.addTrack({ language, role, name });
    setSnapshot(snapshot);
    const trackId = (snapshot.result as { track_id?: string } | undefined)?.track_id;
    if (trackId) store.set({ selectedTrackId: trackId, selectedCueId: null });
    notify("Caption track added.", "ok");
    return true;
  }, { retry: () => void addTrack(language, role, name) });
  if (!result) return;
}

export async function importSubtitles(path: string, language = ""): Promise<void> {
  await withBusy("Importing subtitles", async () => {
    const snapshot = await api.importSubtitles(path, language || undefined);
    setSnapshot(snapshot);
    const trackId = (snapshot.result as { track_id?: string } | undefined)?.track_id;
    if (trackId) store.set({ selectedTrackId: trackId, selectedCueId: null });
    const imported = snapshot as Snapshot & { imported?: { cues: number; format: string } };
    notify(`Imported ${imported.imported?.cues ?? 0} cue(s) from ${imported.imported?.format?.toUpperCase() ?? "subtitle"}.`, "ok");
  }, { retry: () => void importSubtitles(path, language) });
}

export interface GenerateOptions {
  engine?: string;
  model?: string;
  lang?: string;
  preset?: string;
  force?: boolean;
}

export async function generateCaptions(options: GenerateOptions): Promise<boolean> {
  const retry = () => void generateCaptions(options);
  store.set({ busy: "Transcribing media", jobLogOpen: true });
  try {
    const started = await api.transcribe({
      engine: options.engine,
      model: options.model,
      lang: options.lang,
      force: options.force,
    });
    setSnapshot(started);
    const transcriptPath = started.transcript_path ?? started.job?.json_path ?? undefined;
    let job = started.job ?? null;
    store.set({ job, jobLogOpen: true });
    if (job?.running) {
      while (job?.running) {
        await sleep(450);
        const polled = await api.job();
        job = polled.job;
        store.set({ job });
        if (!job.running) setSnapshot(polled.snapshot);
      }
    }
    if (!job || job.exit_code !== 0) {
      const detail = job?.error || job?.lines.slice(-4).join("\n") || "Transcription failed.";
      throw new Error(detail);
    }
    store.set({ busy: "Segmenting captions" });
    const segmented = await api.proposals({
      transcript_path: transcriptPath,
      preset: options.preset,
      language: options.lang || undefined,
    });
    setSnapshot(segmented);
    const proposals: Proposal[] = segmented.proposals ?? [];
    store.set({ proposals });
    if (!proposals.length) throw new Error("The transcript contained no caption words.");
    store.set({ busy: "Applying captions" });
    const applied = await api.applyProposals({
      proposals,
      language: options.lang || undefined,
    });
    setSnapshot(applied);
    const resultData = applied.result as { track_id?: string; report?: { applied?: number; retained?: number; review?: unknown[] } } | undefined;
    if (resultData?.track_id) {
      const state = store.get();
      const track = applied.project?.tracks.find((t) => t.id === resultData.track_id);
      const selectionStillValid = state.selectedTrackId === resultData.track_id;
      if (!selectionStillValid) {
        store.set({ selectedTrackId: resultData.track_id, selectedCueId: null });
      }
      if (track) {
        // Selection reconciliation happens in setSnapshot; nothing else needed.
      }
    }
    const report = resultData?.report;
    const bits = [`Applied ${report?.applied ?? proposals.length} caption(s)`];
    if (report?.retained) bits.push(`${report.retained} edited cue(s) kept`);
    if (report?.review && report.review.length) bits.push(`${report.review.length} flagged for review`);
    notify(`${bits.join(" · ")}.`, "ok");
    return true;
  } catch (error) {
    notifyError(error, retry);
    return false;
  } finally {
    store.set({ busy: null });
  }
}

export async function exportProject(payload: {
  outdir: string;
  formats: string[];
  mode?: string;
  track_id?: string;
  include_report?: boolean;
}): Promise<boolean> {
  const result = await withBusy("Exporting", async () => {
    const snapshot = await api.exportProject(payload);
    setSnapshot(snapshot);
    const files = snapshot.files ?? [];
    const outdir = snapshot.outdir ?? payload.outdir;
    store.set({ exported: { files, outdir } });
    notify(`Exported ${files.length} file(s) to ${outdir}.`, "ok");
    return true;
  }, { retry: () => void exportProject(payload) });
  return result === true;
}
