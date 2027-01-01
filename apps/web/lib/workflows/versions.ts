import type { AppEnvironment } from "@/lib/environment-context"

export interface SavedVersion {
  id: string
  version: number
  created_at: string
  created_by_name?: string | null
  active: boolean
}

export interface VersionChanges {
  version: number
  environment: string
  /** The version published there now, or null when none is. */
  published_version: number | null
  added: string[]
  removed: string[]
  changed: { step: string; settings: { setting: string; from: string | null; to: string | null }[] }[]
  order_changed: boolean
  /** Something else differs, and there's nothing to show for it. */
  other?: boolean
  same: boolean
}

export const PLACE: Record<AppEnvironment, string> = { production: "Production", staging: "Staging" }
export const otherPlace = (here: AppEnvironment): AppEnvironment => (here === "production" ? "staging" : "production")

/** A setting's name without the places it sits in: `params.properties.amount` is "amount". */
export function settingName(setting: string): string {
  const words = (setting.split(".").pop() || setting).replace(/_/g, " ")
  return words.charAt(0).toUpperCase() + words.slice(1)
}
