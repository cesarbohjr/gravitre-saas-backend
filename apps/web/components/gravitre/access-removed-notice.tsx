"use client"

import { useEffect } from "react"
import { toast } from "sonner"
import { ACCESS_REMOVED_MESSAGE } from "@/lib/api-error-message"
import { useAuth } from "@/lib/auth-context"
import { ACCESS_REMOVED_CHANGED, getSelectedOrgFromStorage, noteAccessRemoved, wasAccessRemoved } from "@/lib/org-context"

const ID = "access-removed"

/**
 * Says that access was removed, in every open tab, until it is closed or a workspace is chosen.
 * It lives above the workspace boundary because the app moves on to another workspace, or none, and takes the refused
 * page with it.
 */
export function AccessRemovedNotice() {
  const { user, loading } = useAuth()
  const signedIn = Boolean(user)
  useEffect(() => {
    if (loading) return
    if (!signedIn) {
      noteAccessRemoved(false)
      return
    }
    const show = () => {
      if (!wasAccessRemoved()) {
        toast.dismiss(ID)
        return
      }
      const now = getSelectedOrgFromStorage()?.name
      toast.error(ACCESS_REMOVED_MESSAGE, {
        id: ID,
        duration: Infinity,
        description: now ? `You're now in ${now}.` : undefined,
        onDismiss: () => noteAccessRemoved(false),
      })
    }
    show()
    window.addEventListener(ACCESS_REMOVED_CHANGED, show)
    window.addEventListener("storage", show)
    return () => {
      window.removeEventListener(ACCESS_REMOVED_CHANGED, show)
      window.removeEventListener("storage", show)
    }
  }, [loading, signedIn])
  return null
}
