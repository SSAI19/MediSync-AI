import { useEffect, useRef } from "react";

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function useDialogFocus(isOpen) {
  const dialogRef = useRef(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!isOpen || !dialog) return undefined;

    const previousFocus = document.activeElement;
    const focusFallback = dialog.closest("[data-dialog-focus-fallback]");
    const getFocusableElements = () => [...dialog.querySelectorAll(FOCUSABLE_SELECTOR)];
    const focusableElements = getFocusableElements();
    (focusableElements[0] || dialog).focus();

    const trapFocus = (event) => {
      if (event.key !== "Tab") return;
      const currentElements = getFocusableElements();
      if (currentElements.length === 0) {
        event.preventDefault();
        dialog.focus();
        return;
      }

      const first = currentElements[0];
      const last = currentElements[currentElements.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    };

    dialog.addEventListener("keydown", trapFocus);
    return () => {
      dialog.removeEventListener("keydown", trapFocus);
      if (previousFocus instanceof HTMLElement && previousFocus.isConnected) {
        previousFocus.focus();
      } else if (focusFallback instanceof HTMLElement && focusFallback.isConnected) {
        focusFallback.focus();
      }
    };
  }, [isOpen]);

  return dialogRef;
}
