import { newProject, openProject, saveProject } from "../commands";
import { store } from "../state";
import { openPicker } from "./picker";

export function openSaveAsPicker(preferredFolder?: string): void {
  const snapshot = store.get().snapshot;
  const project = snapshot?.project;
  if (!project) return;
  const current = snapshot?.path ?? "";
  const folder = preferredFolder
    ?? (current ? current.replace(/[\\/][^\\/]*$/, "") : project.media.path ? project.media.path.replace(/[\\/][^\\/]*$/, "") : "");
  const defaultName = `${(project.name || "project").replace(/[\\/:*?"<>|]+/g, "-")}.apollo`;
  openPicker({
    title: "Save Apollo project",
    mode: "save",
    kind: "project",
    initialPath: folder,
    defaultName,
    confirmLabel: "Save project",
    onPick: async (path) => {
      await saveProject(path.endsWith(".apollo") ? path : `${path}.apollo`);
    },
  });
}

export function openMediaPickerForNew(): void {
  openPicker({
    title: "Choose media for a new project",
    mode: "file",
    kind: "media",
    confirmLabel: "Create project",
    onPick: async (path) => {
      await newProject(path);
    },
  });
}

export function openProjectPicker(): void {
  openPicker({
    title: "Open Apollo project",
    mode: "file",
    kind: "project",
    confirmLabel: "Open",
    onPick: async (path) => {
      await openProject(path);
    },
  });
}
