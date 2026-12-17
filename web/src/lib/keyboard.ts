export function isEditableTarget(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false;
  const tag = el.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  if (el.isContentEditable) return true;
  return false;
}

export function isButtonLikeTarget(el: EventTarget | null): boolean {
  if (!(el instanceof Element)) return false;
  return el.closest("button, a, summary") !== null;
}
