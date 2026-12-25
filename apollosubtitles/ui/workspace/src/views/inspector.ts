import {
  deleteSelected, mergeSelectedWithNext, nudgeSelected, splitSelected,
  updateCueText, updateCueTiming,
} from "../commands";
import { findSelectedCue, store, type WorkspaceState } from "../state";
import { formatClock, parseTimeInput, provenanceLabel } from "../utils";
import { el } from "./dom";
import { icon } from "./icons";

export class InspectorView {
  root: HTMLElement;
  private emptyBox: HTMLElement;
  private form: HTMLElement;
  private title: HTMLElement;
  private provenanceBadge: HTMLElement;
  private reviewBox: HTMLElement;
  private flagsBox: HTMLElement;
  private textarea: HTMLTextAreaElement;
  private startInput: HTMLInputElement;
  private endInput: HTMLInputElement;
  private durationLabel: HTMLElement;
  private timingError: HTMLElement;
  private wordsLabel: HTMLElement;
  private nudgeBack: HTMLButtonElement;
  private nudgeForward: HTMLButtonElement;
  private splitButton: HTMLButtonElement;
  private mergeButton: HTMLButtonElement;
  private deleteButton: HTMLButtonElement;
  private cueKey = "";
  private textTimer: number | null = null;
  private lastRequestedText = "";
  private lastServerText = "";
  private lastCue: { trackId: string; cueId: string } | null = null;
  private lastIndex = -1;
  private lastHasNext = false;

  constructor() {
    this.emptyBox = el("div", { class: "empty-box small" }, [
      el("span", { class: "empty-icon", html: icon("subtitles", 22) }),
      el("h3", { text: "Nothing selected" }),
      el("p", { text: "Select a caption from the list to edit its text, timing, or split and merge it." }),
    ]);

    this.title = el("h2", { text: "Inspector" });
    this.provenanceBadge = el("span", { class: "badge subtle", text: "" });
    this.reviewBox = el("div", { class: "review-callout", hidden: true });
    this.flagsBox = el("div", { class: "flag-list" });

    this.textarea = el("textarea", {
      class: "text-area",
      rows: "3",
      spellcheck: "true",
      "aria-label": "Caption text",
    }) as HTMLTextAreaElement;
    this.textarea.addEventListener("input", () => {
      if (this.textTimer !== null) window.clearTimeout(this.textTimer);
      this.textTimer = window.setTimeout(() => void this.flushText(), 380);
    });
    this.textarea.addEventListener("blur", () => void this.flushText());
    this.textarea.addEventListener("keydown", (event) => {
      if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
        event.preventDefault();
        void this.flushText();
      }
    });

    this.startInput = el("input", {
      type: "text",
      class: "text-input mono",
      spellcheck: "false",
      "aria-label": "Caption start time",
    }) as HTMLInputElement;
    this.endInput = el("input", {
      type: "text",
      class: "text-input mono",
      spellcheck: "false",
      "aria-label": "Caption end time",
    }) as HTMLInputElement;
    this.startInput.addEventListener("change", () => void this.commitTiming());
    this.endInput.addEventListener("change", () => void this.commitTiming());
    for (const input of [this.startInput, this.endInput]) {
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          input.blur();
        }
      });
    }
    this.durationLabel = el("span", { class: "meta-text mono" });
    this.timingError = el("p", { class: "form-error", role: "alert" });
    this.wordsLabel = el("p", { class: "meta-text" });

    this.nudgeBack = el("button", {
      class: "button secondary small",
      type: "button",
      text: "−100 ms",
      title: "Shift this cue earlier by 100 ms",
    }) as HTMLButtonElement;
    this.nudgeBack.addEventListener("click", () => void nudgeSelected(-100));
    this.nudgeForward = el("button", {
      class: "button secondary small",
      type: "button",
      text: "+100 ms",
      title: "Shift this cue later by 100 ms",
    }) as HTMLButtonElement;
    this.nudgeForward.addEventListener("click", () => void nudgeSelected(100));
    this.splitButton = el("button", {
      class: "button secondary small",
      type: "button",
      html: `${icon("split")}<span>Split at playhead</span>`,
      title: "Split this cue at the playhead (or midpoint)",
    }) as HTMLButtonElement;
    this.splitButton.addEventListener("click", () => void splitSelected());
    this.mergeButton = el("button", {
      class: "button secondary small",
      type: "button",
      html: `${icon("merge")}<span>Merge next</span>`,
      title: "Merge this cue with the next cue",
    }) as HTMLButtonElement;
    this.mergeButton.addEventListener("click", () => void mergeSelectedWithNext());
    this.deleteButton = el("button", {
      class: "button danger small",
      type: "button",
      html: `${icon("trash")}<span>Delete</span>`,
      title: "Delete this cue",
    }) as HTMLButtonElement;
    this.deleteButton.addEventListener("click", () => void deleteSelected());

    this.form = el("div", { class: "inspector-form" }, [
      el("div", { class: "inspector-meta" }, [this.provenanceBadge]),
      this.reviewBox,
      el("label", { class: "field" }, [
        el("span", { class: "field-label", text: "Text" }),
        this.textarea,
      ]),
      el("div", { class: "timing-grid" }, [
        el("label", { class: "field" }, [
          el("span", { class: "field-label", text: "Start" }),
          this.startInput,
        ]),
        el("label", { class: "field" }, [
          el("span", { class: "field-label", text: "End" }),
          this.endInput,
        ]),
      ]),
      el("div", { class: "inspector-line" }, [
        el("span", { class: "meta-text", text: "Duration" }),
        this.durationLabel,
      ]),
      this.timingError,
      this.wordsLabel,
      this.flagsBox,
      el("div", { class: "inspector-actions" }, [
        el("div", { class: "row" }, [this.nudgeBack, this.nudgeForward]),
        el("div", { class: "row wrap" }, [this.splitButton, this.mergeButton]),
        this.deleteButton,
      ]),
    ]);
    this.form.hidden = true;

    this.root = el("section", { class: "panel inspector-panel", "aria-label": "Inspector" }, [
      el("header", { class: "panel-head" }, [
        el("div", {}, [
          el("span", { class: "eyebrow", text: "Selection" }),
          this.title,
        ]),
      ]),
      this.emptyBox,
      this.form,
    ]);
  }

  private async flushText(): Promise<void> {
    if (this.textTimer !== null) {
      window.clearTimeout(this.textTimer);
      this.textTimer = null;
    }
    if (!this.lastCue) return;
    const value = this.textarea.value;
    if (value === this.lastRequestedText && value === this.lastServerText) return;
    this.lastRequestedText = value;
    const ok = await updateCueText(this.lastCue.trackId, this.lastCue.cueId, value);
    if (!ok) {
      this.textTimer = null;
    }
  }

  private async commitTiming(): Promise<void> {
    if (!this.lastCue) return;
    const start = parseTimeInput(this.startInput.value);
    const end = parseTimeInput(this.endInput.value);
    if (start === null || end === null) {
      this.timingError.textContent = "Use seconds (1.25) or MM:SS.mmm (00:01.250).";
      return;
    }
    this.timingError.textContent = "";
    const ok = await updateCueTiming(this.lastCue.trackId, this.lastCue.cueId, start, end);
    if (!ok) {
      const state = store.get();
      const selected = findSelectedCue(state);
      if (selected) {
        this.startInput.value = formatClock(selected.cue.start_ms);
        this.endInput.value = formatClock(selected.cue.end_ms);
      }
    }
  }

  update(state: WorkspaceState): void {
    const selected = findSelectedCue(state);
    if (!selected) {
      this.emptyBox.hidden = false;
      this.form.hidden = true;
      this.cueKey = "";
      this.lastCue = null;
      if (this.textTimer !== null) window.clearTimeout(this.textTimer);
      return;
    }
    const { track, cue, index } = selected;
    this.emptyBox.hidden = true;
    this.form.hidden = false;
    this.lastCue = { trackId: track.id, cueId: cue.id };
    const key = `${track.id}:${cue.id}`;
    const cueChanged = key !== this.cueKey;
    if (cueChanged) {
      if (this.textTimer !== null) {
        window.clearTimeout(this.textTimer);
        this.textTimer = null;
      }
      this.cueKey = key;
      this.textarea.value = cue.text;
      this.lastRequestedText = cue.text;
      this.lastServerText = cue.text;
      this.timingError.textContent = "";
      this.startInput.value = formatClock(cue.start_ms);
      this.endInput.value = formatClock(cue.end_ms);
    } else {
      if (document.activeElement !== this.textarea && cue.text !== this.textarea.value
          && this.textTimer === null) {
        this.textarea.value = cue.text;
        this.lastRequestedText = cue.text;
      }
      if (cue.text !== this.lastServerText) this.lastServerText = cue.text;
      if (document.activeElement !== this.startInput) {
        this.startInput.value = formatClock(cue.start_ms);
      }
      if (document.activeElement !== this.endInput) {
        this.endInput.value = formatClock(cue.end_ms);
      }
    }
    this.title.textContent = `Cue ${index + 1}`;
    this.lastIndex = index;
    this.lastHasNext = index + 1 < track.cues.length;

    const busy = Boolean(state.busy);
    const disabled = busy;
    this.textarea.disabled = disabled;
    this.startInput.disabled = disabled;
    this.endInput.disabled = disabled;
    this.nudgeBack.disabled = disabled;
    this.nudgeForward.disabled = disabled;
    this.splitButton.disabled = disabled || cue.end_ms - cue.start_ms < 2;
    this.mergeButton.disabled = disabled || !this.lastHasNext;
    this.deleteButton.disabled = disabled;

    this.durationLabel.textContent = formatClock(cue.end_ms - cue.start_ms);
    const confidence = cue.confidence ?? this.averageConfidence(cue.words);
    const provBits = [provenanceLabel(cue.provenance)];
    if (confidence !== null && confidence !== undefined) {
      provBits.push(`${Math.round(confidence * 100)}% confidence`);
    }
    this.provenanceBadge.textContent = provBits.join(" · ");
    this.provenanceBadge.className = `badge ${cue.edited ? "warn" : "subtle"}`;

    if (cue.review) {
      this.reviewBox.hidden = false;
      this.reviewBox.replaceChildren(
        el("strong", { text: "Needs review" }),
        el("p", { text: cue.review.reason }),
      );
    } else {
      this.reviewBox.hidden = true;
      this.reviewBox.replaceChildren();
    }

    const flags = state.snapshot?.view?.tracks?.[track.id]?.cues?.[cue.id] ?? [];
    this.flagsBox.replaceChildren();
    for (const flag of flags) {
      this.flagsBox.append(el("span", {
        class: `badge ${flag.code === "review" || flag.code === "low-confidence" ? "warn" : "subtle"}`,
        text: `${flag.code}: ${flag.label}`,
      }));
    }

    const words = cue.words ?? [];
    if (words.length) {
      const startWord = words[0];
      const endWord = words[words.length - 1];
      this.wordsLabel.textContent = `${words.length} word timing${words.length === 1 ? "" : "s"} · ${formatClock(startWord.start_ms)} → ${formatClock(endWord.end_ms)}`;
    } else {
      this.wordsLabel.textContent = "No word timings for this cue.";
    }
  }

  private averageConfidence(words: Array<{ confidence?: number }>): number | null {
    const values = words.map((w) => w.confidence).filter((v): v is number => typeof v === "number");
    if (!values.length) return null;
    return values.reduce((a, b) => a + b, 0) / values.length;
  }
}
