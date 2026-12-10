import { useEffect, useRef, type ReactNode } from "react"
import { currentPlatform } from "../lib/platform"
import { Icon } from "./icons"

/**
 * A bottom sheet: modal, titled, closed by its close button, Escape or the scrim. Focus moves to the
 * close button on opening; the caller returns it to the control that opened the sheet.
 */
export function Sheet(props: { id: string; title: string; closeLabel?: string; onClose: () => void; children: ReactNode; className?: string }) {
  const { id, title, closeLabel = "Close", onClose, children, className } = props
  const close = useRef<HTMLButtonElement>(null)
  useEffect(() => { close.current?.focus() }, [])
  const android = currentPlatform() === "android"
  return (
    <>
      <div className="scrim" aria-hidden="true" onClick={onClose} />
      <div className={`sheet${className ? ` ${className}` : ""}`} role="dialog" aria-modal="true" aria-labelledby={`${id}-heading`} onKeyDown={(e) => { if (e.key === "Escape") onClose() }}>
        <div className="grab" aria-hidden="true" />
        <div className="sheet-head">
          {android ? null : <button ref={close} className="nav-btn" onClick={onClose}><Icon name="x" size={22} /><span className="sr-only">{closeLabel}</span></button>}
          <h2 id={`${id}-heading`} className="sheet-title">{title}</h2>
          {android ? <button ref={close} className="nav-btn" onClick={onClose}><Icon name="x" size={22} /><span className="sr-only">{closeLabel}</span></button> : <span className="nav-sp" aria-hidden="true" />}
        </div>
        {children}
      </div>
    </>
  )
}
