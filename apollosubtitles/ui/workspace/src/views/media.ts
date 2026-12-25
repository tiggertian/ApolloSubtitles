import { setCurrentTime, setMedia } from "../commands";
import { store, type WorkspaceState } from "../state";
import type { Cue } from "../types";
import { basename, formatBytes, formatClock } from "../utils";
import { el } from "./dom";
import { icon } from "./icons";
import { openPicker } from "./picker";

export class MediaView {
  root: HTMLElement;
  private stage: HTMLElement;
  private video: HTMLVideoElement;
  private audio: HTMLAudioElement;
  private overlay: HTMLElement;
  private overlayText: HTMLElement;
  private timeLabel: HTMLElement;
  private durationLabel: HTMLElement;
  private metaLabel: HTMLElement;
  private emptyState: HTMLElement;
  private currentSrc = "";
  private lastSeekNonce = -1;
  private pendingSeekMs: number | null = null;
  private activeCueId: string | null = null;

  constructor() {
    this.video = el("video", {
      class: "media-video",
      controls: true,
      preload: "metadata",
      playsinline: true,
    }) as HTMLVideoElement;
    this.audio = el("audio", {
      class: "media-audio",
      controls: true,
      preload: "metadata",
    }) as HTMLAudioElement;
    this.video.addEventListener("timeupdate", () => setCurrentTime(this.activeMedia().currentTime * 1000));
    this.audio.addEventListener("timeupdate", () => setCurrentTime(this.activeMedia().currentTime * 1000));
    this.video.addEventListener("loadedmetadata", () => {
      if (this.pendingSeekMs !== null) {
        this.activeMedia().currentTime = this.pendingSeekMs / 1000;
        this.pendingSeekMs = null;
      }
      this.updateTimeLabels();
    });
    this.audio.addEventListener("loadedmetadata", () => {
      if (this.pendingSeekMs !== null) {
        this.activeMedia().currentTime = this.pendingSeekMs / 1000;
        this.pendingSeekMs = null;
      }
      this.updateTimeLabels();
    });
    this.video.addEventListener("error", () => {
      store.set({ notice: { text: "Could not load project media in the preview.", kind: "error" } });
    });
    this.audio.addEventListener("error", () => {
      store.set({ notice: { text: "Could not load project audio in the preview.", kind: "error" } });
    });

    this.overlayText = el("p", { class: "preview-caption-text" });
    this.overlay = el("div", { class: "preview-caption", "aria-live": "off" }, [this.overlayText]);
    this.overlay.hidden = true;

    this.emptyState = el("div", { class: "media-empty" });
    this.stage = el("div", { class: "media-stage" }, [
      this.video,
      this.audio,
      this.overlay,
      this.emptyState,
    ]);

    this.timeLabel = el("span", { class: "mono", text: "00:00.000" });
    this.durationLabel = el("span", { class: "mono", text: "—" });
    this.metaLabel = el("p", { class: "meta-text", text: "No media selected." });

    const changeButton = el("button", {
      class: "button secondary small",
      type: "button",
      html: `${icon("film")}<span>Change media</span>`,
    }) as HTMLButtonElement;
    changeButton.addEventListener("click", () => this.pickMedia());

    this.root = el("section", { class: "panel media-panel", "aria-label": "Media preview" }, [
      el("header", { class: "panel-head" }, [
        el("div", {}, [
          el("span", { class: "eyebrow", text: "Media" }),
          el("h2", { text: "Preview" }),
        ]),
        changeButton,
      ]),
      this.stage,
      el("div", { class: "media-footer" }, [
        el("div", { class: "media-time" }, [this.timeLabel, el("span", { class: "muted", text: "/" }), this.durationLabel]),
        this.metaLabel,
      ]),
    ]);
  }

  private activeMedia(): HTMLVideoElement | HTMLAudioElement {
    return this.video.hidden ? this.audio : this.video;
  }

  private pickMedia(): void {
    openPicker({
      title: "Choose media",
      mode: "file",
      kind: "media",
      confirmLabel: "Use media",
      onPick: async (path) => {
        await setMedia(path);
      },
    });
  }

  private updateTimeLabels(): void {
    const state = store.get();
    this.timeLabel.textContent = formatClock(state.currentTimeMs);
    const media = this.activeMedia();
    const durationMs = Number.isFinite(media.duration) && media.duration > 0
      ? media.duration * 1000
      : state.snapshot?.project?.media.duration_ms;
    this.durationLabel.textContent = durationMs ? formatClock(durationMs) : "—";
  }

  update(state: WorkspaceState): void {
    const project = state.snapshot?.project;
    if (!project) return;
    const media = project.media;
    const path = media.path || "";
    if (path !== this.currentSrc) {
      this.currentSrc = path;
      this.video.removeAttribute("src");
      this.audio.removeAttribute("src");
      if (path) {
        const src = `/api/project/media?v=${encodeURIComponent(path)}`;
        if (media.kind === "audio") {
          this.audio.src = src;
          this.audio.load();
        } else {
          this.video.src = src;
          this.video.load();
        }
      }
    }
    const hasMedia = Boolean(path);
    this.video.hidden = !hasMedia || media.kind === "audio";
    this.audio.hidden = !hasMedia || media.kind !== "audio";
    this.overlay.hidden = !hasMedia;
    this.emptyState.hidden = hasMedia;
    if (!hasMedia) {
      this.emptyState.innerHTML = "";
      this.emptyState.append(
        el("span", { class: "empty-icon", html: icon("film", 28) }),
        el("h3", { text: "No media in this project" }),
        el("p", { text: "Choose media to preview it against your captions and generate automatic captions." }),
        el("button", {
          class: "button primary",
          type: "button",
          html: `${icon("plus")}<span>Choose media</span>`,
          onclick: () => this.pickMedia(),
        }),
      );
      this.metaLabel.textContent = "No media selected.";
      this.overlay.hidden = true;
    } else {
      const parts: string[] = [basename(path)];
      if (media.kind) parts.push(media.kind);
      if (media.width && media.height) parts.push(`${media.width}×${media.height}`);
      if (media.fps) parts.push(`${media.fps.toFixed(2)} fps`);
      if (media.duration_ms) parts.push(formatClock(media.duration_ms));
      if (media.size) parts.push(formatBytes(media.size));
      this.metaLabel.textContent = parts.join(" · ");
    }

    if (state.seekNonce !== this.lastSeekNonce) {
      this.lastSeekNonce = state.seekNonce;
      if (hasMedia && state.seekTargetMs !== null) {
        const mediaEl = this.activeMedia();
        if (mediaEl.readyState >= 1) {
          mediaEl.currentTime = state.seekTargetMs / 1000;
        } else {
          this.pendingSeekMs = state.seekTargetMs;
        }
      }
    }

    // Active caption overlay from the selected (or primary) track.
    const tracks = project.tracks;
    const track = tracks.find((t) => t.id === state.selectedTrackId)
      ?? tracks.find((t) => t.role === "primary")
      ?? tracks[0];
    let active: Cue | null = null;
    if (track) {
      active = track.cues.find((cue) => state.currentTimeMs >= cue.start_ms && state.currentTimeMs < cue.end_ms) ?? null;
    }
    this.overlay.hidden = !active;
    if (active) {
      this.overlayText.textContent = active.text;
      if (this.activeCueId !== active.id) {
        this.activeCueId = active.id;
      }
    }
    this.updateTimeLabels();
  }
}
