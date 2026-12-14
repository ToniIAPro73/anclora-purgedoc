import React, { useCallback, useEffect, useId, useRef, useState } from "react";
import { AlertTriangle } from "lucide-react";

/**
 * Anclora Design System pattern "status flag" (docs/components/status-flag.md): a contextual incident marker that sits
 * out of flow inside `.ac-status-flag-anchor`, next to an action. The message is a floating bubble shown on hover, on
 * keyboard focus and, on touch devices, on tap. It never changes the size of the form or moves another element.
 * Render it only while there is an incident.
 */
export default function StatusFlag({ title, message, tone = "warning", testId = "status-flag" }) {
  const id = useId();
  const root = useRef(null);
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);

  useEffect(() => {
    if (!open) return undefined;
    const onPointerDown = (event) => { if (root.current && !root.current.contains(event.target)) close(); };
    const onKeyDown = (event) => { if (event.key === "Escape") close(); };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => { document.removeEventListener("pointerdown", onPointerDown); document.removeEventListener("keydown", onKeyDown); };
  }, [open, close]);

  // Touch toggles on tap; mouse and keyboard rely on hover / :focus-visible (no script needed).
  const onClick = (event) => {
    const touch = event.nativeEvent && event.nativeEvent.pointerType === "touch";
    if (touch) setOpen((value) => !value);
  };

  return (
    <span ref={root} className="ac-status-flag" data-tone={tone} data-open={open ? "true" : "false"} data-testid={testId}>
      <button
        type="button"
        className="ac-status-flag__trigger"
        aria-label={title}
        aria-describedby={`${id}-bubble`}
        onClick={onClick}
        onKeyDown={(event) => { if (event.key === "Escape") event.currentTarget.blur(); }}
        onBlur={close}
        data-testid={`${testId}-trigger`}
      >
        <AlertTriangle aria-hidden="true" focusable="false" />
      </button>
      <span id={`${id}-bubble`} role="tooltip" className="ac-status-flag__bubble" data-testid={`${testId}-bubble`}>{message}</span>
      <span role="status" className="ac-status-flag__sr">{message}</span>
    </span>
  );
}
