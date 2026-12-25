import {
  addTrack, importSubtitles, insertCueAtPlayhead, selectCue, selectTrack,
} from "../commands";
import { store, type WorkspaceState } from "../state";
import type { Cue, Track } from "../types";
import { formatClock } from "../utils";
import { el } from "./dom";
import { openGenerateDialog } from "./generateDialog";
import { icon } from "./icons";
import { modalField, openModal } from "./modal";
import { openPicker } from "./picker";

function openTrackDialog(): void {
  const snapshot = store.get().snapshot;
  const project = snapshot?.project;
  if (!project) return;
  const handle = openModal("Add caption track");
  const existing = project.tracks;
  const nextLanguage = existing.some((t) => t.language === "en") ? "zh" : "en";
  const nextRole = !existing.length ? "primary" : !existing.some((t) => t.role === "secondary") ? "secondary" : "translation";
  const languageInput = el("input", {
    type: "text",
    class: "text-input",
    value: nextLanguage,
    placeholder: "en, zh, ja…",
    spellcheck: "false",
  });
  const roleSelect = el("select", { class: "select-input" }) as HTMLSelectElement;
  for (const [value, label] of [
    ["primary", "Primary"], ["secondary", "Secondary"],
    ["translation", "Translation"], ["caption", "Captions"],
  ]) {
    const option = el("option", { value, text: label }) as HTMLOptionElement;
    roleSelect.append(option);
  }
  roleSelect.value = nextRole;
  const nameInput = el("input", {
    type: "text",
    class: "text-input",
    value: "",
    placeholder: "Track name (optional)",
  });
  const errorBox = el("p", { class: "form-error", role: "alert" });

  const add = async () => {
    const language = languageInput.value.trim();
    if (!/^[A-Za-z][A-Za-z-]{0,15}$/.test(language)) {
      errorBox.textContent = "Enter a valid language code such as en, zh or ja.";
      languageInput.focus();
      return;
    }
    handle.close();
    await addTrack(language, roleSelect.value, nameInput.value.trim());
  };

  handle.body.append(
    modalField("Language", languageInput, "Language code for this caption track."),
    modalField("Role", roleSelect),
    modalField("Name", nameInput),
    errorBox,
  );
  handle.footer.append(
    el("button", { class: "button ghost", type: "button", text: "Cancel", onclick: handle.close }),
    el("button", { class: "button primary", type: "button", text: "Add track", onclick: () => void add() }),
  );
  window.setTimeout(() => languageInput.focus(), 0);
}

export class CaptionsView {
  root: HTMLElement;
  private tabs: HTMLElement;
  private generateButton: HTMLButtonElement;
  private importButton: HTMLButtonElement;
  private addCueButton: HTMLButtonElement;
  private addTrackButton: HTMLButtonElement;
  private list: HTMLElement;
  private emptyBox: HTMLElement;
  private trackSummary: HTMLElement;
  private rows = new Map<string, HTMLElement>();
  private rowCues = new Map<string, Cue>();
  private lastSignature = "";
  private lastSelectedCue: string | null = null;

  constructor() {
    this.addTrackButton = el("button", {
      class: "button ghost small",
      type: "button",
      html: `${icon("plus")}<span>Track</span>`,
      title: "Add a caption track",
    }) as HTMLButtonElement;
    this.addTrackButton.addEventListener("click", openTrackDialog);

    this.generateButton = el("button", {
      class: "button primary small",
      type: "button",
      html: `${icon("wand")}<span>Generate captions</span>`,
      title: "Transcribe the media and turn it into caption proposals",
    }) as HTMLButtonElement;
    this.generateButton.addEventListener("click", openGenerateDialog);

    this.importButton = el("button", {
      class: "button secondary small",
      type: "button",
      html: `${icon("import")}<span>Import subtitles</span>`,
      title: "Import SRT, WebVTT or ASS as a caption track",
    }) as HTMLButtonElement;
    this.importButton.addEventListener("click", () => {
      openPicker({
        title: "Import subtitles",
        mode: "file",
        kind: "subtitle",
        confirmLabel: "Import",
        onPick: (path) => importSubtitles(path),
      });
    });

    this.addCueButton = el("button", {
      class: "button secondary small",
      type: "button",
      html: `${icon("plus")}<span>Add cue</span>`,
      title: "Insert a cue at the playhead",
    }) as HTMLButtonElement;
    this.addCueButton.addEventListener("click", () => void insertCueAtPlayhead());

    this.tabs = el("div", { class: "track-tabs", role: "tablist", "aria-label": "Caption tracks" });
    this.trackSummary = el("span", { class: "meta-text" });
    this.list = el("div", { class: "caption-list", role: "listbox", "aria-label": "Captions" });
    this.emptyBox = el("div", { class: "empty-box" });

    this.root = el("section", { class: "panel captions-panel", "aria-label": "Captions" }, [
      el("header", { class: "panel-head captions-head" }, [
        el("div", {}, [
          el("span", { class: "eyebrow", text: "Captions" }),
          el("h2", { text: "Caption track" }),
        ]),
        this.addTrackButton,
      ]),
      this.tabs,
      el("div", { class: "caption-toolbar" }, [
        this.generateButton,
        this.importButton,
        this.addCueButton,
        this.trackSummary,
      ]),
      this.list,
      this.emptyBox,
    ]);
  }

  private renderTabs(tracks: Track[], selectedId: string | null): void {
    this.tabs.replaceChildren();
    if (!tracks.length) {
      this.tabs.hidden = true;
      return;
    }
    this.tabs.hidden = false;
    for (const track of tracks) {
      const isSelected = track.id === selectedId;
      const button = el("button", {
        class: `track-tab${isSelected ? " is-active" : ""}`,
        type: "button",
        role: "tab",
        "aria-selected": isSelected ? "true" : "false",
      }, [
        el("span", { class: "track-tab-name", text: track.name || track.language }),
        el("span", { class: "track-tab-meta", text: `${track.role} · ${track.language} · ${track.cues.length}` }),
      ]);
      button.addEventListener("click", () => selectTrack(track.id));
      this.tabs.append(button);
    }
  }

  private renderEmpty(state: WorkspaceState, track: Track | null): void {
    this.emptyBox.replaceChildren();
    this.emptyBox.hidden = false;
    this.list.hidden = true;
    if (!track) {
      this.emptyBox.append(
        el("span", { class: "empty-icon", html: icon("subtitles", 26) }),
        el("h3", { text: "No caption track yet" }),
        el("p", { text: "Generate captions from your media, import an existing subtitle file, or start an empty track." }),
        el("div", { class: "empty-actions" }, [
          el("button", {
            class: "button primary small",
            type: "button",
            html: `${icon("wand")}<span>Generate captions</span>`,
            disabled: !state.snapshot?.project?.media.path,
            onclick: openGenerateDialog,
          }),
          el("button", {
            class: "button secondary small",
            type: "button",
            html: `${icon("import")}<span>Import subtitles</span>`,
            onclick: () => {
              openPicker({
                title: "Import subtitles",
                mode: "file",
                kind: "subtitle",
                confirmLabel: "Import",
                onPick: (path) => importSubtitles(path),
              });
            },
          }),
          el("button", {
            class: "button ghost small",
            type: "button",
            text: "Add empty track",
            onclick: openTrackDialog,
          }),
        ]),
      );
      return;
    }
    this.emptyBox.append(
      el("span", { class: "empty-icon", html: icon("subtitles", 26) }),
      el("h3", { text: "This track has no cues yet" }),
      el("p", { text: "Generate captions from media, import subtitles, or insert a cue at the playhead." }),
      el("div", { class: "empty-actions" }, [
        el("button", {
          class: "button primary small",
          type: "button",
          html: `${icon("wand")}<span>Generate captions</span>`,
          disabled: !state.snapshot?.project?.media.path,
          onclick: openGenerateDialog,
        }),
        el("button", {
          class: "button secondary small",
          type: "button",
          html: `${icon("plus")}<span>Add cue</span>`,
          onclick: () => void insertCueAtPlayhead(),
        }),
      ]),
    );
  }

  private renderList(state: WorkspaceState, track: Track): void {
    this.emptyBox.hidden = true;
    this.list.hidden = false;
    this.list.replaceChildren();
    this.rows.clear();
    this.rowCues.clear();
    const view = state.snapshot?.view?.tracks?.[track.id];
    track.cues.forEach((cue, index) => {
      const flags = view?.cues?.[cue.id] ?? [];
      const hasIssue = flags.length > 0;
      const row = el("button", {
        class: `caption-row${cue.id === state.selectedCueId ? " is-selected" : ""}${hasIssue ? " has-issue" : ""}`,
        type: "button",
        role: "option",
        "aria-selected": cue.id === state.selectedCueId ? "true" : "false",
        "data-cue-id": cue.id,
      }, [
        el("span", { class: "caption-index mono", text: String(index + 1) }),
        el("span", { class: "caption-body" }, [
          el("span", { class: "caption-topline" }, [
            el("span", { class: "caption-times mono" }, [
              el("span", { text: formatClock(cue.start_ms) }),
              el("span", { class: "caption-times-sep", text: "→" }),
              el("span", { text: formatClock(cue.end_ms) }),
            ]),
            el("span", { class: "caption-badges" }, [
              ...(cue.edited ? [el("span", { class: "badge subtle", text: "edited" })] : []),
              ...(cue.review ? [el("span", { class: "badge warn", text: "review" })] : []),
              ...(hasIssue ? [el("span", {
                class: "badge warn",
                text: flags[0].label || flags[0].code,
                title: flags.map((f) => `${f.code}: ${f.label}`).join("\n"),
              })] : []),
            ]),
          ]),
          el("span", { class: "caption-text", text: cue.text }),
        ]),
      ]);
      row.addEventListener("click", () => selectCue(track.id, cue.id, true));
      this.rows.set(cue.id, row);
      this.rowCues.set(cue.id, cue);
      this.list.append(row);
    });
  }

  update(state: WorkspaceState): void {
    const snapshot = state.snapshot;
    const project = snapshot?.project;
    if (!project) return;
    const tracks = project.tracks;
    const track = tracks.find((t) => t.id === state.selectedTrackId) ?? tracks[0] ?? null;
    const busy = Boolean(state.busy);
    this.generateButton.disabled = busy || !project.media.path;
    this.importButton.disabled = busy;
    this.addCueButton.disabled = busy || !track;
    this.addTrackButton.disabled = busy;
    this.generateButton.innerHTML = track && track.cues.length
      ? `${icon("wand")}<span>Regenerate captions</span>`
      : `${icon("wand")}<span>Generate captions</span>`;
    const view = snapshot?.view?.tracks?.[track?.id ?? ""];
    this.trackSummary.textContent = track
      ? `${track.cues.length} cue${track.cues.length === 1 ? "" : "s"}${view?.counts && Object.keys(view.counts).length ? ` · ${Object.values(view.counts).reduce((a, b) => a + b, 0)} flag(s)` : ""}`
      : "";

    this.renderTabs(tracks, state.selectedTrackId);

    if (!track) {
      this.lastSignature = "";
      this.renderEmpty(state, null);
      return;
    }
    if (!track.cues.length) {
      this.lastSignature = "";
      this.renderEmpty(state, track);
      return;
    }
    // Rebuild only when document/selection changes; time updates just move active class.
    const signature = JSON.stringify([track.id, track.cues, state.selectedCueId, view?.cues]);
    if (signature !== this.lastSignature) {
      this.lastSignature = signature;
      this.renderList(state, track);
    } else if (state.selectedCueId !== this.lastSelectedCue) {
      this.lastSelectedCue = state.selectedCueId;
      for (const [id, row] of this.rows) {
        row.classList.toggle("is-selected", id === state.selectedCueId);
      }
    }
    this.lastSelectedCue = state.selectedCueId;
    for (const [id, row] of this.rows) {
      const cue = this.rowCues.get(id);
      const active = cue ? state.currentTimeMs >= cue.start_ms && state.currentTimeMs < cue.end_ms : false;
      row.classList.toggle("is-playing", active);
    }
  }
}
