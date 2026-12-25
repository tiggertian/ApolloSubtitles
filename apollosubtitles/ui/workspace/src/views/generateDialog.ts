import { generateCaptions } from "../commands";
import { store } from "../state";
import { el } from "./dom";
import { modalField, openModal } from "./modal";

export function openGenerateDialog(): void {
  const state = store.get();
  const project = state.snapshot?.project;
  if (!project) return;
  if (!project.media.path) {
    store.set({
      notice: {
        text: "Add media to this project before generating captions.",
        kind: "error",
      },
    });
    return;
  }
  const handle = openModal("Generate captions from media");
  const settings = project.settings;
  const engineInfo = state.snapshot?.engine;

  const presetSelect = el("select", { class: "select-input" }) as HTMLSelectElement;
  for (const preset of ["standard", "compact-social", "relaxed-reading"]) {
    const option = el("option", { value: preset, text: preset.replace("-", " ") }) as HTMLOptionElement;
    presetSelect.append(option);
  }
  presetSelect.value = settings.captions.preset || "standard";

  const engineSelect = el("select", { class: "select-input" }) as HTMLSelectElement;
  for (const engine of ["auto", "whisper", "autosubs"]) {
    const option = el("option", { value: engine, text: engine === "whisper" ? "whisper.cpp (local)" : engine === "autosubs" ? "AutoSubs" : "Automatic" }) as HTMLOptionElement;
    engineSelect.append(option);
  }
  engineSelect.value = settings.transcription.engine || "auto";

  const modelSelect = el("select", { class: "select-input" }) as HTMLSelectElement;
  const models = engineInfo?.whisper?.models ?? [];
  const modelNames = models.length ? models.map((m) => m.name) : ["large-v3-turbo", "large-v3", "medium", "small"];
  for (const name of modelNames) {
    const option = el("option", { value: name, text: name }) as HTMLOptionElement;
    modelSelect.append(option);
  }
  const configured = settings.transcription.model || "";
  const wantedModel = modelNames.includes(configured)
    ? configured
    : (engineInfo?.whisper?.default && modelNames.includes(engineInfo.whisper.default)
      ? engineInfo.whisper.default
      : (configured || modelNames[0]));
  if (!modelNames.includes(wantedModel)) {
    const option = el("option", { value: wantedModel, text: wantedModel }) as HTMLOptionElement;
    modelSelect.append(option);
  }
  modelSelect.value = wantedModel;

  const langInput = el("input", {
    type: "text",
    class: "text-input",
    value: settings.transcription.language || "",
    placeholder: "Auto-detect (or en, zh, ja…)",
    spellcheck: "false",
  });
  const forceCheck = el("input", { type: "checkbox" }) as HTMLInputElement;
  forceCheck.checked = false;
  const errorBox = el("p", { class: "form-error", role: "alert" });

  const start = async () => {
    errorBox.textContent = "";
    handle.close();
    await generateCaptions({
      engine: engineSelect.value,
      model: modelSelect.value,
      lang: langInput.value.trim(),
      preset: presetSelect.value,
      force: forceCheck.checked,
    });
  };

  handle.body.append(
    modalField("Caption preset", presetSelect, "Presets are conservative; individual limits live in project settings."),
    modalField("Transcription engine", engineSelect),
    modalField("Model", modelSelect),
    modalField("Language", langInput, "Leave empty to let the engine detect the language."),
    modalField("Transcript cache", el("label", { class: "check-label" }, [
      forceCheck,
      el("span", { text: "Re-transcribe even if a cached transcript exists" }),
    ])),
    el("p", { class: "muted", text: "Transcription runs locally. Caption proposals are applied as one editable, undoable operation; edited cues are preserved." }),
    errorBox,
  );
  handle.footer.append(
    el("button", { class: "button ghost", type: "button", text: "Cancel", onclick: handle.close }),
    el("button", { class: "button primary", type: "button", text: "Generate captions", onclick: () => void start() }),
  );
}
