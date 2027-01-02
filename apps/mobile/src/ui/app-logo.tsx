import { useState } from "react"
import { providerMark } from "@companion/brands"
import { Mark } from "./icons"

/** An app's own mark, or its first letter when there is none or it can't load. */
export function AppLogo({ app, size, dark, base }: { app: string; size: number; dark: boolean; base: string }) {
  const [failed, setFailed] = useState(false)
  const mark = providerMark(app)
  if (app === "gravitre") return <Mark size={size} />
  if (!mark || failed) return <span aria-hidden="true" className="brief-letter" style={{ width: size, height: size }}>{app.slice(0, 1).toUpperCase()}</span>
  const plate = !dark && mark.lightPlate ? " plate-ink" : dark && mark.darkPlate ? " plate-bone" : ""
  return <img className={`brief-logo${plate}`} src={`${base}${dark ? mark.srcDark : mark.src}`} alt="" width={size} height={size} onError={() => setFailed(true)} />
}
