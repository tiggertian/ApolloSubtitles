import "./tokens.css";
import "./style.css";

import {
  newProject, redo, refreshProject, saveProject, undo,
} from "./commands";
import { store, type WorkspaceState } from "./state";
import { el } from "./views/dom";
import { HeaderView, initTheme } from "./views/header";
import { icon, logoMark } from "./views/icons";
import { CaptionsView } from "./views/captions";
import { InspectorView } from "./views/inspector";
import { IssuesView } from "./views/issues";
import { MediaView } from "./views/media";
import {
  openMediaPickerForNew, openProjectPicker, openSaveAsPicker,
} from "./views/saveDialog";
import { BannerView, StatusBarView } from "./views/status";

class WorkspaceApp {
  private root: HTMLElement;
  private screen: HTMLElement;
  private header: HeaderView;
  private banner: BannerView;
  private statusbar: StatusBarView;
  private workspace: HTMLElement;
  private media: MediaView;
  private captions: CaptionsView;
  private inspector: InspectorView;
  private issues: IssuesView;
  private placeholder: HTMLElement;

  constructor(root: HTMLElement) {
    this.root = root;
    this.root.classList.add("app-shell");
    this.header = new HeaderView();
    this.banner = new BannerView();
    this.statusbar = new StatusBarView();
    this.screen = el("main", { class: "workspace-main", id: "main-content" });
    this.placeholder = el("div", { class: "placeholder-slot" });
    this.media = new MediaView();
    this.captions = new CaptionsView();
    this.inspector = new InspectorView();
    this.issues = new IssuesView();
    this.workspace = el("div", { class: "workspace-grid" }, [
      this.media.root,
      this.captions.root,
      el("div", { class: "right-rail" }, [
        this.inspector.root,
        this.issues.root,
      ]),
    ]);
    this.workspace.hidden = true;
    this.screen.append(this.placeholder, this.workspace);
    this.root.append(this.header.root, this.banner.root, this.screen, this.statusbar.root);
  }

  private renderPlaceholder(state: WorkspaceState): void {
    this.placeholder.replaceChildren();
    this.placeholder.hidden = false;
    this.workspace.hidden = true;
    if (!state.booted || state.loading) {
      const grid = el("div", { class: "skeleton-grid", "aria-label": "Loading workspace" }, [
        el("div", { class: "panel skeleton-panel" }, [
          el("div", { class: "skeleton skeleton-title" }),
          el("div", { class: "skeleton skeleton-media" }),
          el("div", { class: "skeleton skeleton-line" }),
        ]),
        el("div", { class: "panel skeleton-panel" }, [
          el("div", { class: "skeleton skeleton-title" }),
          el("div", { class: "skeleton skeleton-toolbar" }),
          ...Array.from({ length: 5 }, () => el("div", { class: "skeleton skeleton-row" })),
        ]),
        el("div", { class: "panel skeleton-panel" }, [
          el("div", { class: "skeleton skeleton-title" }),
          el("div", { class: "skeleton skeleton-row" }),
          el("div", { class: "skeleton skeleton-row" }),
        ]),
      ]);
      this.placeholder.append(grid);
      return;
    }
    if (state.error) {
      this.placeholder.append(el("section", { class: "center-state", role: "alert" }, [
        el("span", { class: "center-icon", html: icon("alert", 30) }),
        el("h1", { text: "Couldn’t load the workspace" }),
        el("p", { text: state.error }),
        el("button", {
          class: "button primary",
          type: "button",
          html: `${icon("refresh")}<span>Try again</span>`,
          onclick: () => void refreshProject(),
        }),
      ]));
      return;
    }
    this.placeholder.append(el("section", { class: "empty-screen" }, [
      el("div", { class: "empty-hero" }, [
        el("span", { class: "empty-brand", html: logoMark(52) }),
        el("span", { class: "eyebrow", text: "ApolloSubtitles workspace" }),
        el("h1", { text: "Open media. Get captions. Make them right." }),
        el("p", {
          class: "lede",
          text: "One project for automatic captions, edits, timing, styles and export. Everything stays local — no account, upload or API key is needed for the core workflow.",
        }),
        el("div", { class: "empty-actions" }, [
          el("button", {
            class: "button primary large",
            type: "button",
            html: `${icon("film")}<span>New project from media</span>`,
            onclick: openMediaPickerForNew,
          }),
          el("button", {
            class: "button secondary large",
            type: "button",
            html: `${icon("folder")}<span>Open .apollo project</span>`,
            onclick: openProjectPicker,
          }),
        ]),
        el("button", {
          class: "link-button",
          type: "button",
          text: "Start with an empty project",
          onclick: () => void newProject(),
        }),
      ]),
      el("div", { class: "empty-steps" }, [
        el("div", { class: "empty-step" }, [
          el("span", { class: "step-num mono", text: "01" }),
          el("h2", { text: "Get captions" }),
          el("p", { text: "Transcribe media locally, segment words at sentence and pause boundaries, or import an existing subtitle file." }),
        ]),
        el("div", { class: "empty-step" }, [
          el("span", { class: "step-num mono", text: "02" }),
          el("h2", { text: "Make them right" }),
          el("p", { text: "Edit text and timing, split or merge cues, review flagged lines, and undo any change." }),
        ]),
        el("div", { class: "empty-step" }, [
          el("span", { class: "step-num mono", text: "03" }),
          el("h2", { text: "Export finished" }),
          el("p", { text: "Save a portable .apollo project and write SRT, WebVTT or ASS files." }),
        ]),
      ]),
    ]));
  }

  update(state: WorkspaceState): void {
    this.header.update(state);
    this.banner.update(state);
    this.statusbar.update(state);
    const open = Boolean(state.booted && !state.error && state.snapshot?.open && state.snapshot?.project);
    if (!open) {
      this.renderPlaceholder(state);
      return;
    }
    this.placeholder.hidden = true;
    this.placeholder.replaceChildren();
    this.workspace.hidden = false;
    this.media.update(state);
    this.captions.update(state);
    this.inspector.update(state);
    this.issues.update(state);
  }
}

function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target.isContentEditable;
}

function bindShortcuts(): void {
  document.addEventListener("keydown", (event) => {
    const mod = event.metaKey || event.ctrlKey;
    if (!mod) return;
    const key = event.key.toLowerCase();
    if (key === "s") {
      event.preventDefault();
      const state = store.get();
      if (!state.snapshot?.open) return;
      if (state.snapshot.path) void saveProject();
      else openSaveAsPicker();
      return;
    }
    if (key === "z" && !isEditableTarget(event.target)) {
      event.preventDefault();
      if (event.shiftKey) void redo();
      else void undo();
    }
  });
}

initTheme();
const root = document.getElementById("workspace-root");
if (root) {
  const app = new WorkspaceApp(root);
  store.subscribe((state) => app.update(state));
  bindShortcuts();
  void refreshProject();
}
