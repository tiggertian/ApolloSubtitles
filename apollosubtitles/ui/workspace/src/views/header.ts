import { redo, saveProject, undo } from "../commands";
import { store, type WorkspaceState } from "../state";
import { el } from "./dom";
import { openExportDialog } from "./exportDialog";
import { icon, logoMark } from "./icons";
import {
  openMediaPickerForNew, openProjectPicker, openSaveAsPicker,
} from "./saveDialog";
import { basename } from "../utils";

export class HeaderView {
  root: HTMLElement;
  private undoButton: HTMLButtonElement;
  private redoButton: HTMLButtonElement;
  private saveButton: HTMLButtonElement;
  private saveAsButton: HTMLButtonElement;
  private exportButton: HTMLButtonElement;
  private projectLabel: HTMLElement;
  private savedLabel: HTMLElement;

  constructor() {
    const newButton = el("button", {
      class: "button ghost",
      type: "button",
      html: `${icon("plus")}<span>New</span>`,
      title: "Create a project from media",
      "aria-label": "New project from media",
    }) as HTMLButtonElement;
    newButton.addEventListener("click", openMediaPickerForNew);

    const openButton = el("button", {
      class: "button ghost",
      type: "button",
      html: `${icon("folder")}<span>Open</span>`,
      title: "Open an .apollo project",
      "aria-label": "Open project",
    }) as HTMLButtonElement;
    openButton.addEventListener("click", openProjectPicker);

    this.saveButton = el("button", {
      class: "button ghost",
      type: "button",
      html: `${icon("save")}<span>Save</span>`,
      title: "Save project (Cmd/Ctrl+S)",
      "aria-label": "Save project",
    }) as HTMLButtonElement;
    this.saveButton.addEventListener("click", () => {
      const snapshot = store.get().snapshot;
      if (!snapshot?.open) return;
      if (snapshot.path) void saveProject();
      else openSaveAsPicker();
    });

    this.saveAsButton = el("button", {
      class: "icon-button",
      type: "button",
      "aria-label": "Save project as",
      title: "Save As",
      html: icon("saveAs"),
    }) as HTMLButtonElement;
    this.saveAsButton.addEventListener("click", () => {
      if (store.get().snapshot?.open) openSaveAsPicker();
    });

    this.undoButton = el("button", {
      class: "icon-button",
      type: "button",
      "aria-label": "Undo",
      html: icon("undo"),
    }) as HTMLButtonElement;
    this.undoButton.addEventListener("click", () => void undo());

    this.redoButton = el("button", {
      class: "icon-button",
      type: "button",
      "aria-label": "Redo",
      html: icon("redo"),
    }) as HTMLButtonElement;
    this.redoButton.addEventListener("click", () => void redo());

    this.exportButton = el("button", {
      class: "button primary",
      type: "button",
      html: `${icon("export")}<span>Export</span>`,
      title: "Export SRT, WebVTT or ASS",
      "aria-label": "Export captions",
    }) as HTMLButtonElement;
    this.exportButton.addEventListener("click", () => openExportDialog());

    this.projectLabel = el("strong", { class: "project-name", text: "ApolloSubtitles" });
    this.savedLabel = el("span", { class: "saved-state", text: "Workspace" });

    const brand = el("div", { class: "brand" }, [
      el("span", { class: "brand-mark", html: logoMark(28) }),
      el("div", { class: "brand-copy" }, [
        el("span", { class: "brand-title", text: "ApolloSubtitles" }),
        el("div", { class: "project-meta" }, [this.projectLabel, this.savedLabel]),
      ]),
    ]);

    const actions = el("div", { class: "topbar-actions" }, [
      newButton,
      openButton,
      el("span", { class: "toolbar-separator", "aria-hidden": "true" }),
      this.undoButton,
      this.redoButton,
      el("span", { class: "toolbar-separator", "aria-hidden": "true" }),
      this.saveButton,
      this.saveAsButton,
      this.exportButton,
    ]);

    this.root = el("header", { class: "topbar" }, [brand, actions]);
  }

  update(state: WorkspaceState): void {
    const snapshot = state.snapshot;
    const project = snapshot?.project;
    const open = Boolean(snapshot?.open && project);
    const busy = Boolean(state.busy);
    this.projectLabel.textContent = project ? project.name : "Workspace";
    if (!open) {
      this.savedLabel.textContent = "Local-first";
    } else if (snapshot?.conflict) {
      this.savedLabel.textContent = "Disk conflict";
      this.savedLabel.className = "saved-state is-error";
    } else if (snapshot?.dirty) {
      this.savedLabel.textContent = snapshot.path ? "Saving…" : "Unsaved";
      this.savedLabel.className = "saved-state is-dirty";
    } else if (snapshot?.path) {
      this.savedLabel.textContent = `Saved · ${basename(snapshot.path)}`;
      this.savedLabel.className = "saved-state is-saved";
    } else {
      this.savedLabel.textContent = "Not saved yet";
      this.savedLabel.className = "saved-state";
    }
    if (!open || snapshot?.conflict) this.savedLabel.className = snapshot?.conflict ? "saved-state is-error" : "saved-state";
    this.undoButton.disabled = !open || !snapshot?.can_undo || busy;
    this.undoButton.title = snapshot?.history?.undo_label ? `Undo ${snapshot.history.undo_label}` : "Undo";
    this.redoButton.disabled = !open || !snapshot?.can_redo || busy;
    this.redoButton.title = snapshot?.history?.redo_label ? `Redo ${snapshot.history.redo_label}` : "Redo";
    this.saveButton.disabled = !open || busy;
    this.saveAsButton.disabled = !open || busy;
    this.exportButton.disabled = !open || busy || !(project?.tracks ?? []).length;
  }
}
