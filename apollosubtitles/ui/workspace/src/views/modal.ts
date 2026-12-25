import { el } from "./dom";
import { icon } from "./icons";

export interface ModalHandle {
  close: () => void;
  body: HTMLElement;
  footer: HTMLElement;
}

export function openModal(title: string, options: { onClose?: () => void } = {}): ModalHandle {
  document.querySelectorAll(".modal-backdrop").forEach((node) => node.remove());
  const backdrop = el("div", { class: "modal-backdrop", role: "presentation" });
  const dialog = el("section", {
    class: "modal",
    role: "dialog",
    "aria-modal": "true",
    "aria-label": title,
  });
  const close = () => {
    document.removeEventListener("keydown", onKey);
    backdrop.remove();
    options.onClose?.();
  };
  const onKey = (event: KeyboardEvent) => {
    if (event.key === "Escape") {
      event.preventDefault();
      close();
    }
  };
  const header = el("header", { class: "modal-head" }, [
    el("h2", { text: title }),
    el("button", {
      class: "icon-button",
      type: "button",
      "aria-label": "Close dialog",
      html: icon("close"),
    }),
  ]);
  header.querySelector("button")?.addEventListener("click", close);
  const body = el("div", { class: "modal-body" });
  const footer = el("footer", { class: "modal-foot" });
  dialog.append(header, body, footer);
  backdrop.append(dialog);
  backdrop.addEventListener("mousedown", (event) => {
    if (event.target === backdrop) close();
  });
  document.addEventListener("keydown", onKey);
  document.body.append(backdrop);
  return { close, body, footer };
}

export function modalField(label: string, control: HTMLElement, hint?: string): HTMLElement {
  return el("label", { class: "field" }, [
    el("span", { class: "field-label", text: label }),
    control,
    ...(hint ? [el("span", { class: "field-hint", text: hint })] : []),
  ]);
}
