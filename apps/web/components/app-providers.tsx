"use client"

import type { ReactNode } from "react"
import { ThemeProvider } from "@/components/theme-provider"
import { MotionProvider } from "@/components/motion-provider"
import { ViewModeProvider } from "@/lib/view-mode-context"
import { Toaster } from "@/components/ui/sonner"
import { NotificationProvider } from "@/components/gravitre/notification-center"
import { OnboardingProvider } from "@/components/gravitre/onboarding-checklist"
import { AuthProvider } from "@/lib/auth-context"
import { OrgSyncBootstrap } from "@/components/gravitre/org-sync-bootstrap"
import { AccessRemovedNotice } from "@/components/gravitre/access-removed-notice"
import { WorkspaceBoundary } from "@/components/gravitre/workspace-boundary"
import { EnterpriseBrandingProvider } from "@/lib/enterprise-branding-context"
import { EntitlementsProvider } from "@/lib/entitlements-context"
import { UserProfileProvider } from "@/lib/user-profile-context"
import { AccountProfileSync } from "@/components/gravitre/account-profile-sync"
import { GravitreAIWorkspaceProvider } from "@/components/gravitre/ai-workspace-provider"
import { AiFullPageSlotProvider } from "@/components/gravitre/ai-full-page-slot"
import { GravitreAIWorkspaceHost } from "@/components/gravitre/ai-workspace-host"
import { GravitreAIHelper } from "@/components/gravitre/ai-helper"
import { GravitreAIShortcutListener } from "@/components/gravitre/ai-shortcut-listener"
import { GravitreAIPresenceAnnouncer } from "@/components/gravitre/ai-presence-announcer"
import { GravitreAIAuthGate } from "@/components/gravitre/ai-auth-gate"

/**
 * Full signed-in operator shell — mounted only on non-marketing routes.
 */
export function AppProviders({ children }: { children: ReactNode }) {
  return (
    <ThemeProvider
      attribute="class"
      defaultTheme="light"
      storageKey="gravitre-app-theme"
      enableSystem={false}
      disableTransitionOnChange
    >
      <MotionProvider>
        <AuthProvider>
          <OrgSyncBootstrap />
          <AccessRemovedNotice />
          {/* Everything below holds workspace data, so it is dropped and remounted on a switch. */}
          <WorkspaceBoundary>
          <EnterpriseBrandingProvider>
            <EntitlementsProvider>
              <UserProfileProvider>
                <AccountProfileSync />
                <NotificationProvider>
                  <OnboardingProvider>
                    <ViewModeProvider>
                      {/*
                        Mounted once, above the app shell (app/(app)/layout.tsx) — see
                        docs/delivery/ai-agent-floating-workspace-architecture-2026-09-07.md
                        Finding A5 / Part B1. Must never move inside a
                        per-page tree, or it loses the one property Phase 2+
                        depends on: surviving route navigation unremounted.
                      */}
                      <GravitreAIWorkspaceProvider>
                        <AiFullPageSlotProvider>
                          {children}
                          {/*
                            One auth boundary for the whole assistant. The
                            provider stays above it so float state survives
                            route changes; everything that renders or opens
                            authenticated AI UI sits below it.
                          */}
                          <GravitreAIAuthGate>
                            <GravitreAIWorkspaceHost />
                            <GravitreAIHelper />
                            <GravitreAIShortcutListener />
                            <GravitreAIPresenceAnnouncer />
                          </GravitreAIAuthGate>
                        </AiFullPageSlotProvider>
                      </GravitreAIWorkspaceProvider>
                    </ViewModeProvider>
                  </OnboardingProvider>
                </NotificationProvider>
              </UserProfileProvider>
            </EntitlementsProvider>
          </EnterpriseBrandingProvider>
          </WorkspaceBoundary>
          <Toaster position="bottom-right" />
        </AuthProvider>
      </MotionProvider>
    </ThemeProvider>
  )
}
