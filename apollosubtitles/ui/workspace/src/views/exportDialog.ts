import { exportProject } from "../commands";
import { store } from "../state";
import { el } from "./dom";
import { modalField, openModal } from "./modal";
import { openPicker } from "./picker";

export function openExportDialog(): void {
  const state = store.get();
  const project = state.snapshot?.project;
  if (!project) return;
  const handle = openModal("Export finished captions");
  const projectPath = state.snapshot?.path;
  const mediaPath = project.media.path;
  const defaultOutdir = projectPath
    ? projectPath.replace(/[\\/][^\\/]*$/, "")
    : mediaPath
      ? mediaPath.replace(/[\\/][^\\/]*$/, "")
      : "";

  const outdirInput = el("input", {
    type: "text",
    class: "text-input",
    value: defaultOutdir,
    placeholder: "/path/to/output folder",
    spellcheck: "false",
    autocomplete: "off",
  });
  const browseButton = el("button", { class: "button secondary", type: "button", text: "Browse" });
  browseButton.addEventListener("click", () => {
    openPicker({
      title: "Choose export folder",
      mode: "folder",
      initialPath: outdirInput.value.trim(),
      confirmLabel: "Use this folder",
      onPick: (path) => {
        outdirInput.value = path;
        // Reopen export dialog with the chosen folder prefilled.
        openExportDialogWithFolder(path);
      },
    });
  });

  const tracks = project.tracks;
  const trackSelect = el("select", { class: "select-input" }) as HTMLSelectElement;
  const allOption = el("option", { value: "", text: "Bilingual / all main tracks" }) as HTMLOptionElement;
  trackSelect.append(allOption);
  for (const track of tracks) {
    const option = el("option", {
      value: track.id,
      text: `${track.name || track.language} · ${track.role} (${track.cues.length})`,
    }) as HTMLOptionElement;
    trackSelect.append(option);
  }
  if (state.selectedTrackId) trackSelect.value = state.selectedTrackId;
  if (!tracks.length) {
    trackSelect.disabled = true;
    allOption.textContent = "No caption tracks yet";
  }

  const formats = ["srt", "vtt", "ass"] as const;
  const checks = formats.map((fmt) => {
    const input = el("input", { type: "checkbox", value: fmt }) as HTMLInputElement;
    input.checked = fmt === "srt" || fmt === "vtt" || fmt === "ass";
    return input;
  });
  const reportCheck = el("input", { type: "checkbox" }) as HTMLInputElement;
  reportCheck.checked = false;

  const errorBox = el("p", { class: "form-error", role: "alert" });

  const doExport = async () => {
    const outdir = outdirInput.value.trim();
    const selectedFormats = checks.filter((c) => c.checked).map((c) => c.value);
    if (!outdir) {
      errorBox.textContent = "Choose an output folder.";
      outdirInput.focus();
      return;
    }
    if (!selectedFormats.length) {
      errorBox.textContent = "Choose at least one format (SRT, WebVTT, or ASS).";
      return;
    }
    if (!tracks.length) {
      errorBox.textContent = "Add or generate a caption track before exporting.";
      return;
    }
    errorBox.textContent = "";
    const payload: {
      outdir: string;
      formats: string[];
      mode: string;
      track_id?: string;
      include_report?: boolean;
    } = {
      outdir,
      formats: selectedFormats,
      mode: trackSelect.value ? "project" : "project",
      include_report: reportCheck.checked,
    };
    if (trackSelect.value) payload.track_id = trackSelect.value;
    const ok = await exportProject(payload);
    if (ok) handle.close();
    else errorBox.textContent = store.get().notice?.text ?? "Export failed.";
  };

  handle.body.append(
    modalField("Output folder", el("div", { class: "row" }, [outdirInput, browseButton])),
    modalField("Caption track", trackSelect, "Leave as bilingual/all to pair primary + secondary tracks."),
    modalField("Formats", el("div", { class: "check-row" }, checks.map((input) =>
      el("label", { class: "check-label" }, [input, el("span", { text: input.value.toUpperCase() })]),
    ))),
    modalField("Report", el("label", { class: "check-label" }, [
      reportCheck,
      el("span", { text: "Also write a timing report CSV" }),
    ])),
    errorBox,
  );
  handle.footer.append(
    el("button", { class: "button ghost", type: "button", text: "Cancel", onclick: handle.close }),
    el("button", { class: "button primary", type: "button", text: "Export", onclick: () => void doExport() }),
  );
}

function openExportDialogWithFolder(folder: string): void {
  openExportDialog();
  const input = document.querySelector<HTMLInputElement>(".modal .text-input");
  if (input) input.value = folder;
}
