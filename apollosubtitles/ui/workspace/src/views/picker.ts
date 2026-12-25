import { api } from "../api";
import { el } from "./dom";
import { icon } from "./icons";
import { modalField, openModal } from "./modal";
import type { BrowseResult } from "../types";
import { formatBytes } from "../utils";

export interface PickerOptions {
  title: string;
  kind?: string;
  mode: "file" | "folder" | "save";
  initialPath?: string;
  defaultName?: string;
  confirmLabel?: string;
  onPick: (path: string) => void | Promise<void>;
}

export function openPicker(options: PickerOptions): void {
  const handle = openModal(options.title);
  let currentPath = options.initialPath ?? "";
  let currentData: BrowseResult | null = null;
  let loading = true;
  let loadError: string | null = null;

  const pathInput = el("input", {
    type: "text",
    class: "text-input",
    value: currentPath,
    placeholder: "/path/to/folder",
    spellcheck: "false",
    autocomplete: "off",
  });
  const fileNameInput = el("input", {
    type: "text",
    class: "text-input",
    value: options.defaultName ?? "",
    placeholder: "project.apollo",
    spellcheck: "false",
    autocomplete: "off",
  });
  const listing = el("div", { class: "picker-list", role: "listbox", "aria-label": "Files" });
  const status = el("div", { class: "picker-status" });
  const goButton = el("button", { class: "button secondary small", type: "button", text: "Go" });
  const upButton = el("button", {
    class: "icon-button",
    type: "button",
    "aria-label": "Parent folder",
    html: icon("chevronUp"),
  });

  const choose = async (path: string) => {
    handle.close();
    await options.onPick(path);
  };

  const confirmButton = el("button", {
    class: "button primary",
    type: "button",
    text: options.confirmLabel ?? (options.mode === "folder" ? "Choose folder" : "Choose"),
  });
  confirmButton.disabled = true;
  confirmButton.addEventListener("click", () => {
    if (!currentData) return;
    if (options.mode === "folder") {
      void choose(currentPath || currentData.path);
    } else if (options.mode === "save") {
      const name = fileNameInput.value.trim();
      if (!name) {
        status.textContent = "Enter a file name.";
        fileNameInput.focus();
        return;
      }
      const joined = `${currentPath.replace(/[\\/]$/, "")}/${name}`;
      void choose(joined);
    }
  });
  fileNameInput.addEventListener("input", () => {
    confirmButton.disabled = !currentData || !fileNameInput.value.trim();
  });

  const load = async (path: string): Promise<void> => {
    loading = true;
    loadError = null;
    render();
    try {
      const data = await api.browse(path, options.kind ?? "");
      currentData = data;
      currentPath = data.path;
      pathInput.value = data.path;
      loading = false;
    } catch (error) {
      loading = false;
      loadError = error instanceof Error ? error.message : String(error);
    }
    render();
  };

  const render = (): void => {
    listing.replaceChildren();
    status.textContent = "";
    if (loading) {
      confirmButton.disabled = true;
      for (let i = 0; i < 5; i += 1) {
        listing.append(el("div", { class: "skeleton skeleton-row" }));
      }
      upButton.disabled = true;
      return;
    }
    if (loadError) {
      confirmButton.disabled = true;
      upButton.disabled = true;
      listing.append(el("div", { class: "picker-error" }, [
        el("p", { text: loadError }),
        el("button", {
          class: "button secondary small",
          type: "button",
          text: "Try again",
          onclick: () => void load(pathInput.value.trim()),
        }),
      ]));
      return;
    }
    if (!currentData) return;
    upButton.disabled = !currentData.parent;
    confirmButton.disabled = options.mode === "file";
    if (options.mode === "save") confirmButton.disabled = !fileNameInput.value.trim();

    for (const entry of currentData.dirs) {
      const row = el("button", { class: "picker-row", type: "button", role: "option" }, [
        el("span", { class: "picker-icon", html: icon("folder") }),
        el("span", { class: "picker-name", text: entry.name }),
      ]);
      row.addEventListener("click", () => void load(entry.path));
      row.addEventListener("dblclick", () => void load(entry.path));
      listing.append(row);
    }
    for (const entry of currentData.files) {
      const row = el("button", { class: "picker-row", type: "button", role: "option" }, [
        el("span", { class: "picker-icon", html: icon("subtitles") }),
        el("span", { class: "picker-name", text: entry.name }),
        el("span", { class: "picker-meta", text: formatBytes(entry.size) }),
      ]);
      if (options.mode === "file") {
        row.addEventListener("click", () => void choose(entry.path));
        row.addEventListener("dblclick", () => void choose(entry.path));
      } else {
        row.disabled = false;
        row.classList.add("is-static");
      }
      listing.append(row);
    }
    if (!currentData.dirs.length && !currentData.files.length) {
      listing.append(el("div", { class: "empty-inline" }, [
        el("p", { text: "This folder has no matching items." }),
      ]));
    }
    listing.append(el("div", { class: "picker-count", text: `${currentData.dirs.length} folders · ${currentData.files.length} files` }));
  };

  goButton.addEventListener("click", () => void load(pathInput.value.trim()));
  pathInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      void load(pathInput.value.trim());
    }
  });
  upButton.addEventListener("click", () => {
    if (currentData?.parent) void load(currentData.parent);
  });

  handle.body.append(
    modalField("Folder", el("div", { class: "row" }, [
      upButton,
      pathInput,
      goButton,
    ])),
    ...(options.mode === "save" ? [modalField("File name", fileNameInput)] : []),
    listing,
    status,
  );
  handle.footer.append(
    el("button", { class: "button ghost", type: "button", text: "Cancel", onclick: handle.close }),
    confirmButton,
  );
  void load(currentPath);
}
