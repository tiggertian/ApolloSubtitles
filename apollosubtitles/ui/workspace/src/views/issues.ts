import { selectCue } from "../commands";
import { store, type WorkspaceState } from "../state";
import { formatClock } from "../utils";
import { el } from "./dom";
import { icon } from "./icons";

export class IssuesView {
  root: HTMLElement;
  private countBadge: HTMLElement;
  private list: HTMLElement;
  private emptyBox: HTMLElement;
  private lastSignature = "";

  constructor() {
    this.countBadge = el("span", { class: "badge subtle", text: "0" });
    this.list = el("div", { class: "issue-list", role: "list" });
    this.emptyBox = el("div", { class: "empty-box small" }, [
      el("span", { class: "empty-icon", html: icon("check", 22) }),
      el("h3", { text: "Nothing flagged" }),
      el("p", { text: "Overlong, too-fast, too-short, dangling, or low-confidence captions will appear here for review." }),
    ]);
    this.root = el("section", { class: "panel issues-panel", "aria-label": "Issues" }, [
      el("header", { class: "panel-head" }, [
        el("div", {}, [
          el("span", { class: "eyebrow", text: "Review" }),
          el("h2", { text: "Issues" }),
        ]),
        this.countBadge,
      ]),
      this.list,
      this.emptyBox,
    ]);
  }

  update(state: WorkspaceState): void {
    const snapshot = state.snapshot;
    const project = snapshot?.project;
    if (!project) return;
    const issues = snapshot?.view?.issues ?? [];
    const signature = JSON.stringify([issues, state.selectedTrackId, state.selectedCueId]);
    this.countBadge.textContent = String(issues.length);
    this.countBadge.className = `badge ${issues.length ? "warn" : "subtle"}`;
    this.emptyBox.hidden = issues.length > 0;
    this.list.hidden = issues.length === 0;
    if (signature === this.lastSignature) return;
    this.lastSignature = signature;
    this.list.replaceChildren();
    for (const issue of issues) {
      const track = project.tracks.find((t) => t.id === issue.track_id);
      const cue = track?.cues.find((c) => c.id === issue.cue_id);
      if (!track || !cue) continue;
      const active = state.selectedTrackId === track.id && state.selectedCueId === cue.id;
      const button = el("button", {
        class: `issue-row${active ? " is-selected" : ""}`,
        type: "button",
        role: "listitem",
      }, [
        el("span", { class: "issue-code", text: issue.code.replace("-", " ") }),
        el("span", { class: "issue-detail", text: issue.label }),
        el("span", { class: "issue-meta mono", text: `${formatClock(cue.start_ms, false)} · ${track.language}` }),
        el("span", { class: "issue-text", text: cue.text }),
      ]);
      button.addEventListener("click", () => selectCue(track.id, cue.id, true));
      this.list.append(button);
    }
  }
}
