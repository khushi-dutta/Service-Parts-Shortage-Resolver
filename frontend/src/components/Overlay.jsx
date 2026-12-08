import React, { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";

export function Overlay({ title, onClose, children, drawer = false, wide = false }) {
  const ref = useRef(null);
  useEffect(() => {
    const dialog = ref.current;
    const previous = document.activeElement;
    const overflow = document.body.style.overflow;
    dialog.showModal();
    document.body.style.overflow = "hidden";
    return () => { dialog.close(); document.body.style.overflow = overflow; previous?.focus?.(); };
  }, []);
  return createPortal(<dialog ref={ref} className={`overlay-dialog ${drawer ? "overlay-drawer" : ""} ${wide ? "overlay-wide" : ""}`}
    aria-label={title} onCancel={(e) => { e.preventDefault(); onClose(); }}
    onClick={(e) => { if (e.target === e.currentTarget) { const r = e.currentTarget.getBoundingClientRect(); if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) onClose(); } }}>
    <div className="overlay-heading"><h2>{title}</h2><button className="btn btn-ghost icon-button" aria-label={`Close ${title}`} onClick={onClose}><X size={18} /></button></div>
    <div className="overlay-body">{children}</div>
  </dialog>, document.body);
}
