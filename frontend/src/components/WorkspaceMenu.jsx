import React, { useEffect, useRef } from "react";
import { ChevronDown } from "lucide-react";

export function WorkspaceMenu({ label, children }) {
  const ref = useRef(null);
  useEffect(() => {
    function close(event) {
      if (event.key === "Escape" || (event.type === "pointerdown" && !ref.current?.contains(event.target))) {
        if (event.key === "Escape" && ref.current?.open) ref.current.querySelector("summary")?.focus();
        if (ref.current) ref.current.open = false;
      }
    }
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", close);
    return () => { document.removeEventListener("pointerdown", close); document.removeEventListener("keydown", close); };
  }, []);
  return <details className="workspace-menu" ref={ref}>
    <summary className="btn" aria-label={label}>{label}<ChevronDown size={14} /></summary>
    <div className="menu-panel" onClick={(event) => {
      if (event.target.closest("button")) ref.current.open = false;
    }}>{children}</div>
  </details>;
}
