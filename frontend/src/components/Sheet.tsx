import { useEffect, useRef, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import './Sheet.css';

// Sheet — the reusable bottom-sheet / modal primitive behind every money action and the trade flow. A
// blurred scrim over the app, a card that slides up from the bottom (centered + capped width on desktop, so
// it reads as a dialog there and a sheet on mobile). Closes on Esc, on scrim click, and on the grab handle;
// locks body scroll while open; moves focus into the sheet and restores it on close. Portaled to <body> so
// it's never clipped by a positioned ancestor. Respects prefers-reduced-motion (theme.css disables the
// slide). Presentational only — callers own the content and the submit logic.

type SheetProps = {
  open: boolean;
  onClose: () => void;
  title?: string;
  subtitle?: ReactNode;
  children: ReactNode;
  /** hide the little grab handle (e.g. a confirmation with no drag affordance) */
  hideGrab?: boolean;
};

export function Sheet({ open, onClose, title, subtitle, children, hideGrab }: SheetProps) {
  const cardRef = useRef<HTMLDivElement>(null);
  const restoreFocus = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!open) return;
    restoreFocus.current = document.activeElement as HTMLElement | null;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    cardRef.current?.focus();
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose();
    }
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = prevOverflow;
      restoreFocus.current?.focus?.();
    };
  }, [open, onClose]);

  if (!open) return null;

  return createPortal(
    <div className="sheet-scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div
        className="sheet"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        ref={cardRef}
      >
        {!hideGrab && <button className="sheet__grab" aria-label="Close" onClick={onClose} />}
        {title && <h3 className="sheet__title">{title}</h3>}
        {subtitle && <div className="sheet__subtitle">{subtitle}</div>}
        {children}
      </div>
    </div>,
    document.body,
  );
}
