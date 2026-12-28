"use client"

import { INTELLIGENCE_PAGE_FRAME } from "@/lib/design-system"
import { AppShell } from "@/components/gravitre/app-shell"
import { NucleoIntelligence } from "@/components/icons/nucleo/semantic"
import { EmptyState } from "@/components/gravitre/empty-state"
import { GravitrePageHeader } from "@/components/gravitre/nodus-product"
import { IntelligenceShell } from "@/components/intelligence/shell"
import { ModelStudioStage } from "@/components/intelligence/pages/model-studio-stage"
import { AskGravitreSummonButton } from "@/components/intelligence/ask-gravitre-summon-button"
import { useAuth } from "@/lib/auth-context"

export default function ModelStudioPage() {
  const { user } = useAuth()

  if (!user) {
    return (
      <AppShell title="Model Studio">
        <EmptyState title="Sign in required" description="Log in to create and train models." />
      </AppShell>
    )
  }

  return (
    <AppShell title="Model Studio">
      <div className={INTELLIGENCE_PAGE_FRAME} data-composition="create">
        <GravitrePageHeader art="feature-assignment-workflow"
          eyebrow="Build / Models"
          title="Model Studio"
          description="Create, train, check and deploy a model, step by step."
          icon={<NucleoIntelligence className="h-5 w-5" />}
          actions={<AskGravitreSummonButton label="Plan model work" prompt="Help me choose the purpose, preparation and evidence needed for model work. Keep registration, training, evaluation and deployment distinct." />}
        />
        <IntelligenceShell activeTab="models" loadState="READY">
          <ModelStudioStage enabled={Boolean(user)} />
        </IntelligenceShell>
      </div>
    </AppShell>
  )
}
