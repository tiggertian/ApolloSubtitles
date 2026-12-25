import { dismissNotice, refreshProject, reloadProject } from "../commands";
import { store, type WorkspaceState } from "../state";
import { el } from "./dom";
import { icon } from "./icons";
import { openSaveAsPicker } from "./saveDialog";

export class BannerView {
  root: HTMLElement;
  private lastKey = "";

  constructor() {
    this.root = el("div", { class: "banner-slot", "aria-live": "polite" });
  }

  update(state: WorkspaceState): void {
    const snapshot = state.snapshot;
    const notice = state.notice;
    const key = JSON.stringify([Boolean(snapshot?.conflict), notice?.text, notice?.kind, Boolean(notice?.retry)]);
    if (key === this.lastKey) return;
    this.lastKey = key;
    this.root.replaceChildren();
    if (snapshot?.conflict) {
      const conflict = el("div", { class: "banner is-error", role: "alert" }, [
        el("span", { class: "banner-icon", html: icon("alert") }),
        el("div", { class: "banner-copy" }, [
          el("strong", { text: "Project changed on disk" }),
          el("span", { text: snapshot.conflict }),
        ]),
        el("div", { class: "banner-actions" }, [
          el("button", {
            class: "button secondary small",
            type: "button",
            html: `${icon("refresh")}<span>Reload from disk</span>`,
            onclick: () => void reloadProject(),
          }),
          el("button", {
            class: "button primary small",
            type: "button",
            text: "Save As…",
            onclick: () => openSaveAsPicker(),
          }),
        ]),
      ]);
      this.root.append(conflict);
    }
    if (notice) {
      const banner = el("div", { class: `banner is-${notice.kind}`, role: notice.kind === "error" ? "alert" : "status" }, [
        el("span", { class: "banner-icon", html: icon(notice.kind === "error" ? "alert" : notice.kind === "ok" ? "check" : "info") }),
        el("div", { class: "banner-copy" }, [
          el("span", { text: notice.text }),
        ]),
        el("div", { class: "banner-actions" }, [
          ...(notice.retry ? [el("button", {
            class: "button secondary small",
            type: "button",
            text: "Try again",
            onclick: () => {
              const retry = notice.retry;
              dismissNotice();
              retry?.();
            },
          })] : []),
          el("button", {
            class: "icon-button small",
            type: "button",
            "aria-label": "Dismiss message",
            html: icon("close", 14),
            onclick: dismissNotice,
          }),
        ]),
      ]);
      this.root.append(banner);
    }
  }
}

export class StatusBarView {
  root: HTMLElement;
  private left: HTMLElement;
  private right: HTMLElement;
  private logToggle: HTMLButtonElement;
  private logPanel: HTMLElement;
  private logPre: HTMLElement;
  private logTitle: HTMLElement;

  constructor() {
    this.left = el("div", { class: "status-left" });
    this.right = el("div", { class: "status-right" });
    this.logToggle = el("button", {
      class: "button ghost small",
      type: "button",
      text: "Job log",
      onclick: () => store.set({ jobLogOpen: !store.get().jobLogOpen }),
    });
    this.logTitle = el("span", { class: "log-title" });
    this.logPre = el("pre", { class: "job-log-lines" });
    this.logPanel = el("div", { class: "job-log", hidden: true }, [
      el("div", { class: "job-log-head" }, [this.logTitle, this.logToggle]),
      this.logPre,
    ]);
    this.root = el("footer", { class: "statusbar" }, [
      el("div", { class: "statusbar-row" }, [this.left, this.right]),
      this.logPanel,
    ]);
  }

  update(state: WorkspaceState): void {
    const snapshot = state.snapshot;
    this.left.replaceChildren();
    if (state.busy) {
      this.left.append(el("span", { class: "spinner", "aria-hidden": "true" }), el("span", { text: state.busy }));
    } else if (snapshot?.open && snapshot.project) {
      const tracks = snapshot.project.tracks;
      const cues = tracks.reduce((sum, t) => sum + t.cues.length, 0);
      const issues = snapshot.view?.issues.length ?? 0;
      const bits = [`${tracks.length} track${tracks.length === 1 ? "" : "s"}`, `${cues} cue${cues === 1 ? "" : "s"}`];
      if (issues) bits.push(`${issues} issue${issues === 1 ? "" : "s"}`);
      if (snapshot.transcript) bits.push(`transcript ${snapshot.transcript.word_count} words`);
      this.left.append(el("span", { class: "status-text", text: bits.join(" · ") }));
    } else {
      this.left.append(el("span", { class: "status-text muted", text: "Local-first workspace · media stays on this machine" }));
    }
    const job = state.job ?? snapshot?.job ?? null;
    this.right.replaceChildren();
    if (job && (job.running || job.exit_code !== null || (job.lines?.length ?? 0) > 0)) {
      const status = job.running
        ? "Transcribing…"
        : job.error
          ? "Last job failed"
          : job.exit_code === 0
            ? "Last job ready"
            : "Last job stopped";
      this.right.append(el("span", { class: `status-text${job.error ? " is-error" : ""}`, text: status }));
      this.logToggle.hidden = false;
    } else {
      this.logToggle.hidden = true;
    }
    const showLog = Boolean(job && (state.jobLogOpen || job.running) && (job.lines?.length || job.error));
    this.logPanel.hidden = !showLog;
    if (job && showLog) {
      this.logTitle.textContent = job.running ? "Transcription log" : job.error ? `Error: ${job.error}` : "Transcription log";
      this.logPre.textContent = (job.lines ?? []).join("\n");
      this.logPre.scrollTop = this.logPre.scrollHeight;
    }
  }
}
