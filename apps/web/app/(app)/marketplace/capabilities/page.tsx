"use client"

import { SupportReference } from "@/components/gravitre/support-reference"
import { plainLabel } from "@/lib/display-names"
import { useEffect, useMemo, useRef, useState } from "react"
import type { FormEvent } from "react"
import { useRouter } from "next/navigation"
import useSWR from "swr"
import { plainListingText } from "@/lib/marketplace-text"
import {
  ShieldCheck,
  Package,
  GitBranch,
  AlertTriangle,
  CheckCircle2,
} from "lucide-react"
import { WorkDecisionDialog } from "@/components/gravitre/work-decision-dialog"
import { WorkSectionErrorCard } from "@/components/gravitre/work-section-error-card"
import { AppShell } from "@/components/gravitre/app-shell"
import {
  GravitreEmpty,
  GravitreMetric,
  GravitrePageHeader,
  GravitreSurface,
} from "@/components/gravitre/nodus-product"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { mcpAdminApi, portableCapabilitiesApi } from "@/lib/api"
import type { MCPAdminServer } from "@/lib/api"
import { useAuth } from "@/lib/auth-context"
import { useOrgAdmin } from "@/lib/use-org-admin"
import { toast } from "@/components/agents/overlays/toast"
import { Illustration } from "@/components/gravitre/illustration"

function riskLabel(value?: string) {
  return plainLabel(value, "Not rated")
}

function packageHasMcp(inspection?: Record<string, unknown>) {
  const components = inspection?.components
  return (
    Array.isArray(components) &&
    components.some((component) => {
      if (!component || typeof component !== "object") return false
      return (component as Record<string, unknown>).kind === "mcp"
    })
  )
}

function canPublishPackage(item: {
  source_uri?: string | null
  source_commit_sha?: string | null
  content_digest?: string | null
  signature_status?: string
  publisher_trusted?: boolean
  publisher_verified?: boolean
}) {
  const gitPinned = Boolean(
    item.source_uri && item.source_commit_sha && item.content_digest,
  )
  const trustedSigned = Boolean(
    item.content_digest &&
    item.signature_status === "verified" &&
    (item.publisher_trusted || item.publisher_verified),
  )
  return gitPinned || trustedSigned
}

type CapabilityFilter =
  | "all"
  | "skills"
  | "plugins"
  | "mcp"
  | "connectors"
  | "agents"
  | "plays"
  | "templates"
  | "triggers"

function packageMatchesFilter(
  item: {
    package_format?: string
    inspection?: Record<string, unknown>
  },
  filter: CapabilityFilter,
) {
  if (filter === "all") return true
  const format = String(item.package_format ?? "").toLowerCase()
  const components = Array.isArray(item.inspection?.components)
    ? (item.inspection?.components as Array<Record<string, unknown>>)
    : []
  const kinds = new Set(
    components.map((row) => String(row.kind ?? "").toLowerCase()),
  )
  if (filter === "skills") return format === "agent_skill" || kinds.has("skill")
  if (filter === "plugins")
    return format.includes("plugin") || format === "gravitre"
  if (filter === "mcp") return format === "mcp" || kinds.has("mcp")
  if (filter === "connectors") return kinds.has("connector")
  if (filter === "agents") return kinds.has("agent")
  if (filter === "plays") return kinds.has("play")
  if (filter === "templates") return kinds.has("template")
  if (filter === "triggers") return kinds.has("trigger")
  return true
}

function nativeBindableComponents(item?: {
  inspection?: Record<string, unknown>
}) {
  const rows = Array.isArray(item?.inspection?.components)
    ? (item?.inspection?.components as Array<Record<string, unknown>>)
    : []
  return rows
    .map((row) => ({
      kind: String(row.kind ?? ""),
      name: String(row.name ?? ""),
    }))
    .filter(
      (
        row,
      ): row is {
        kind: "agent" | "play" | "template" | "trigger"
        name: string
      } =>
        ["agent", "play", "template", "trigger"].includes(row.kind) &&
        Boolean(row.name),
    )
}

function targetTypesForComponent(
  kind: "agent" | "play" | "template" | "trigger",
) {
  if (kind === "agent") return ["agent"] as const
  if (kind === "play") return ["play", "workflow"] as const
  if (kind === "template") return ["marketplace_asset"] as const
  return ["workflow_schedule"] as const
}

function securitySummary(scan?: {
  findings?: Array<{ severity?: string }>
  externalHosts?: string[]
  oauthScopes?: string[]
  requiredSecrets?: string[]
}) {
  const findings = scan?.findings ?? []
  const important = findings.filter(
    (row) => row.severity === "critical" || row.severity === "high",
  ).length
  return {
    important: scan?.findings ? important : "Not reported",
    hosts: scan?.externalHosts?.length ?? "Not reported",
    scopes: scan?.oauthScopes?.length ?? "Not reported",
    secrets: scan?.requiredSecrets?.length ?? "Not reported",
  }
}

export default function CapabilityMarketplacePage() {
  const { user } = useAuth()
  const { isAdmin, loading: adminLoading } = useOrgAdmin()
  const router = useRouter()
  const [name, setName] = useState("")
  const [repositoryUrl, setRepositoryUrl] = useState("")
  const [branch, setBranch] = useState("main")
  const [marketplaceRootPath, setMarketplaceRootPath] = useState("")
  const [marketplaceAutoSync, setMarketplaceAutoSync] = useState(false)
  const [busy, setBusy] = useState(false)
  const [packageBusy, setPackageBusy] = useState<string | null>(null)
  const [sourceBusy, setSourceBusy] = useState<string | null>(null)
  const [mcpCredentialInputs, setMcpCredentialInputs] = useState<
    Record<string, { secret: string; header: string }>
  >({})
  const [mcpBusy, setMcpBusy] = useState<string | null>(null)
  const [mcpConnectOpen, setMcpConnectOpen] = useState(false)
  const [mcpConnectBusy, setMcpConnectBusy] = useState(false)
  const [mcpConnect, setMcpConnect] = useState<{
    name: string
    url: string
    authType: "none" | "bearer" | "api_key"
    secret: string
    header: string
  }>({ name: "", url: "", authType: "none", secret: "", header: "X-API-Key" })
  const [historyPackageId, setHistoryPackageId] = useState<string | null>(null)
  const [historyBusy, setHistoryBusy] = useState<string | null>(null)
  const [trustedPublisherName, setTrustedPublisherName] = useState("")
  const [trustedPublisherKey, setTrustedPublisherKey] = useState("")
  const [trustedPublisherMarketplaceSlug, setTrustedPublisherMarketplaceSlug] =
    useState("")
  const [trustBusy, setTrustBusy] = useState(false)
  const [zipFile, setZipFile] = useState<File | null>(null)
  const [zipSigningPublicKey, setZipSigningPublicKey] = useState("")
  const [zipSignature, setZipSignature] = useState("")
  const [zipBusy, setZipBusy] = useState(false)
  const [zipInspection, setZipInspection] = useState<Awaited<
    ReturnType<typeof portableCapabilitiesApi.inspectZip>
  > | null>(null)
  const [capabilityFilter, setCapabilityFilter] =
    useState<CapabilityFilter>("all")
  const [publishValidation, setPublishValidation] = useState<
    Record<
      string,
      Awaited<ReturnType<typeof portableCapabilitiesApi.validatePackage>>
    >
  >({})
  const [bindingPackageId, setBindingPackageId] = useState<string | null>(null)
  const [bindingComponentKey, setBindingComponentKey] = useState("")
  const [bindingTargetType, setBindingTargetType] = useState("")
  const [bindingTargetId, setBindingTargetId] = useState("")
  const [bindingBusy, setBindingBusy] = useState(false)
  const [communitySearch, setCommunitySearch] = useState("")
  const [communityBusy, setCommunityBusy] = useState<string | null>(null)

  const developerKit = useSWR(
    user && isAdmin ? "portable-capability-developer-kit" : null,
    () => portableCapabilitiesApi.developerKit(),
  )
  const communityCatalog = useSWR(
    user && isAdmin ? "portable-capability-community-catalog" : null,
    () => portableCapabilitiesApi.listCommunityCatalog(),
    { revalidateOnFocus: false },
  )
  const packages = useSWR(
    user && isAdmin ? "portable-capability-packages" : null,
    () => portableCapabilitiesApi.listPackages(),
  )
  const usage = useSWR(
    user && isAdmin ? "portable-capability-usage-30d" : null,
    () => portableCapabilitiesApi.usage(30),
  )
  const marketplaces = useSWR(
    user && isAdmin ? "portable-capability-marketplaces" : null,
    () => portableCapabilitiesApi.listMarketplaces(),
  )
  const trustedPublishers = useSWR(
    user && isAdmin ? "portable-capability-trusted-publishers" : null,
    () => portableCapabilitiesApi.listTrustedPublishers(),
  )
  const candidates = useSWR(
    user && isAdmin ? "portable-capability-marketplace-candidates" : null,
    () => portableCapabilitiesApi.listCandidates(),
  )
  const mcpServers = useSWR(
    user && isAdmin ? "portable-capability-mcp-servers" : null,
    () => mcpAdminApi.listServers(),
  )
  const mcpTools = useSWR(
    user && isAdmin ? "portable-capability-mcp-tools" : null,
    () => mcpAdminApi.listTools(),
  )
  const packageVersions = useSWR(
    user && isAdmin && historyPackageId
      ? ["portable-capability-versions", historyPackageId]
      : null,
    () => portableCapabilitiesApi.listVersions(historyPackageId!),
  )
  const nativeBindings = useSWR(
    user && isAdmin && bindingPackageId
      ? ["portable-capability-bindings", bindingPackageId]
      : null,
    () => portableCapabilitiesApi.listBindings(bindingPackageId!),
  )

  const packageRows = packages.data?.items ?? []
  const normalizedCommunitySearch = communitySearch.trim().toLowerCase()
  const communityItems = useMemo(() => {
    const rows = communityCatalog.data?.items ?? []
    if (!normalizedCommunitySearch) return rows
    return rows.filter(
      (item) =>
        item.name.toLowerCase().includes(normalizedCommunitySearch) ||
        item.publisher.toLowerCase().includes(normalizedCommunitySearch) ||
        item.packagePath.toLowerCase().includes(normalizedCommunitySearch),
    )
  }, [communityCatalog.data?.items, normalizedCommunitySearch])
  const filteredPackageRows = packageRows.filter((item) =>
    packageMatchesFilter(item, capabilityFilter),
  )
  const marketplaceRows = marketplaces.data?.items ?? []
  const candidateRows = candidates.data?.items ?? []
  const portableMcpServers = mcpServers.data?.servers ?? []
  const portableMcpTools = mcpTools.data?.tools ?? []
  const pendingCandidates = candidateRows.filter(
    (row) => row.status === "pending_review",
  )
  const quarantined = packageRows.filter(
    (row) => row.status === "quarantined",
  ).length
  const signed = packageRows.filter(
    (row) => row.signature_status === "verified",
  ).length
  const bindablePackages = packageRows.filter(
    (item) =>
      item.status === "installed" && nativeBindableComponents(item).length > 0,
  )
  const bindingPackage = packageRows.find(
    (item) => item.id === bindingPackageId,
  )
  const bindingComponents = nativeBindableComponents(bindingPackage)
  const selectedBindingComponent = bindingComponents.find(
    (row) => `${row.kind}:${row.name}` === bindingComponentKey,
  )
  const bindingTargetTypes = selectedBindingComponent
    ? targetTypesForComponent(selectedBindingComponent.kind)
    : []

  useEffect(() => {
    if (user && !adminLoading && !isAdmin) {
      router.replace("/marketplace/assets")
    }
  }, [adminLoading, isAdmin, router, user])

  const operationLocks = useRef<Record<string, boolean>>({})

  // Settings > MCP servers links here as ?filter=mcp#mcp-servers.
  useEffect(() => {
    if (typeof window === "undefined") return
    if (new URLSearchParams(window.location.search).get("filter") === "mcp") setCapabilityFilter("mcp")
  }, [])
  const mcpSectionReady = Boolean(isAdmin && mcpServers.data)
  useEffect(() => {
    if (!mcpSectionReady || typeof window === "undefined") return
    if (window.location.hash === "#mcp-servers") {
      document.getElementById("mcp-servers")?.scrollIntoView({ block: "start" })
    }
  }, [mcpSectionReady])
  const [decision, setDecision] = useState<{
    title: string
    description: string
    actionLabel: string
    destructive?: boolean
    onConfirm: () => Promise<void>
  } | null>(null)

  async function stageCommunitySource(sourceKey: string) {
    if (operationLocks.current.community) return
    operationLocks.current.community = true
    setCommunityBusy(sourceKey)
    try {
      const result =
        await portableCapabilitiesApi.stageCommunityCatalog(sourceKey)
      toast.success("Sent for review", {
        description: `${result.sync.ingested} package${result.sync.ingested === 1 ? "" : "s"} waiting for an admin. Nothing was installed.`,
      })
      await Promise.allSettled([
        communityCatalog.mutate(),
        marketplaces.mutate(),
        candidates.mutate(),
      ])
    } catch (error) {
      toast.error(
        error instanceof Error
          ? error.message
          : "Couldn't send these for review",
      )
    } finally {
      operationLocks.current.community = false
      setCommunityBusy(null)
    }
  }

  async function createNativeBinding(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (
      !bindingPackageId ||
      !selectedBindingComponent ||
      !bindingTargetType ||
      !bindingTargetId.trim()
    )
      return
    if (operationLocks.current.binding) return
    operationLocks.current.binding = true
    setBindingBusy(true)
    try {
      const result = await portableCapabilitiesApi.createBinding(
        bindingPackageId,
        {
          componentKind: selectedBindingComponent.kind,
          componentName: selectedBindingComponent.name,
          targetType: bindingTargetType as
            | "agent"
            | "play"
            | "workflow"
            | "workflow_schedule"
            | "marketplace_asset",
          targetId: bindingTargetId.trim(),
        },
      )
      if (!result.binding?.id)
        throw new Error(
          "Couldn't confirm the link. Refresh before trying again.",
        )
      toast.success("Link created")
      setBindingTargetId("")
      await Promise.allSettled([nativeBindings.mutate()])
    } catch (error) {
      toast.error(
        error instanceof Error
          ? error.message
          : "Couldn't create the link",
      )
    } finally {
      operationLocks.current.binding = false
      setBindingBusy(false)
    }
  }

  async function deleteNativeBinding(bindingId: string) {
    if (!bindingPackageId) return
    if (operationLocks.current.binding)
      throw new Error(
        "Another operation is still pending. Try again when it finishes.",
      )
    operationLocks.current.binding = true
    setBindingBusy(true)
    try {
      const result = await portableCapabilitiesApi.deleteBinding(
        bindingPackageId,
        bindingId,
      )
      if (result.deleted !== true)
        throw new Error("The server did not confirm binding removal.")
      toast.success("Link removed")
      await Promise.allSettled([nativeBindings.mutate()])
    } finally {
      operationLocks.current.binding = false
      setBindingBusy(false)
    }
  }

  async function inspectZip() {
    if (!zipFile) return
    if (operationLocks.current.zip) return
    operationLocks.current.zip = true
    setZipBusy(true)
    try {
      const result = await portableCapabilitiesApi.inspectZip(zipFile)
      setZipInspection(result)
      if (result.installationAllowed) {
        toast.success("ZIP inspection complete")
      } else {
        toast.error("This package is blocked by capability policy")
      }
    } catch (error) {
      setZipInspection(null)
      toast.error(
        error instanceof Error ? error.message : "ZIP inspection failed",
      )
    } finally {
      operationLocks.current.zip = false
      setZipBusy(false)
    }
  }

  async function installZip() {
    if (!zipFile || !zipInspection?.installationAllowed || !isAdmin) return
    if (operationLocks.current.zip) return
    operationLocks.current.zip = true
    setZipBusy(true)
    try {
      const hasSignatureInputs = Boolean(
        zipSigningPublicKey.trim() || zipSignature.trim(),
      )
      if (
        hasSignatureInputs &&
        (!zipSigningPublicKey.trim() || !zipSignature.trim())
      ) {
        toast.error(
          "Provide both the publisher public key and signature, or leave both blank",
        )
        return
      }
      const result = await portableCapabilitiesApi.installZip(zipFile, {
        signingPublicKeyPem: zipSigningPublicKey.trim() || undefined,
        signature: zipSignature.trim() || undefined,
      })
      if (!result.package?.id)
        throw new Error(
          "No package was returned. Refresh packages before installing again.",
        )
      toast.success("Package added", {
        description: `Status: ${plainLabel(result.package.status, "Not reported")}. ${result.package.status === "quarantined" ? "It can't be used until it is approved." : "Its scripts don't run."}`,
      })
      setZipFile(null)
      setZipSigningPublicKey("")
      setZipSignature("")
      setZipInspection(null)
      await Promise.allSettled([packages.mutate()])
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "ZIP install failed")
    } finally {
      operationLocks.current.zip = false
      setZipBusy(false)
    }
  }

  async function addTrustedPublisher(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!trustedPublisherName.trim() || !trustedPublisherKey.trim()) return
    if (operationLocks.current.trust) return
    operationLocks.current.trust = true
    setTrustBusy(true)
    try {
      await portableCapabilitiesApi.addTrustedPublisher({
        publisherName: trustedPublisherName.trim(),
        publicKeyPem: trustedPublisherKey.trim(),
        marketplacePublisherSlug:
          trustedPublisherMarketplaceSlug.trim() || undefined,
      })
      toast.success("Publisher signing key trusted")
      setTrustedPublisherName("")
      setTrustedPublisherKey("")
      setTrustedPublisherMarketplaceSlug("")
      await trustedPublishers.mutate()
    } catch (error) {
      toast.error(
        error instanceof Error
          ? error.message
          : "Could not trust publisher key",
      )
    } finally {
      operationLocks.current.trust = false
      setTrustBusy(false)
    }
  }

  async function addMarketplace(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!name.trim() || !repositoryUrl.trim()) return
    if (operationLocks.current.source) return
    operationLocks.current.source = true
    setBusy(true)
    try {
      await portableCapabilitiesApi.addMarketplace({
        name: name.trim(),
        repositoryUrl: repositoryUrl.trim(),
        branch: branch.trim() || "main",
        rootPath: marketplaceRootPath.trim() || undefined,
        autoSync: marketplaceAutoSync,
        approvalRequired: true,
      })
      toast.success("Private capability marketplace added")
      setName("")
      setRepositoryUrl("")
      setBranch("main")
      setMarketplaceRootPath("")
      setMarketplaceAutoSync(false)
      await Promise.allSettled([marketplaces.mutate()])
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Could not add marketplace",
      )
    } finally {
      operationLocks.current.source = false
      setBusy(false)
    }
  }

  async function reviewPackage(
    packageId: string,
    status: "installed" | "quarantined" | "disabled",
  ) {
    if (operationLocks.current.package)
      throw new Error(
        "Another operation is still pending. Try again when it finishes.",
      )
    operationLocks.current.package = true
    setPackageBusy(packageId)
    try {
      const result = await portableCapabilitiesApi.reviewPackage(packageId, {
        status,
      })
      if (result.reviewed !== true || result.package?.status !== status)
        throw new Error(
          "The server did not confirm the requested capability status.",
        )
      toast.success(
        status === "installed"
          ? "Capability approved"
          : status === "disabled"
            ? "Capability disabled"
            : "Capability quarantined",
      )
      await Promise.allSettled([packages.mutate()])
    } finally {
      operationLocks.current.package = false
      setPackageBusy(null)
    }
  }

  async function validatePackage(packageId: string) {
    if (operationLocks.current.package) return
    operationLocks.current.package = true
    setPackageBusy(packageId)
    try {
      const report = await portableCapabilitiesApi.validatePackage(packageId)
      setPublishValidation((current) => ({ ...current, [packageId]: report }))
      toast.success(
        report.readyForMarketplace
          ? "Ready to publish"
          : "Capability needs changes before publishing",
        {
          description: report.readyForMarketplace
            ? report.warningCount
              ? `${report.warningCount} warning${report.warningCount === 1 ? "" : "s"} to review`
              : "All checks passed"
            : `${report.errorCount} blocking check${report.errorCount === 1 ? "" : "s"} failed`,
        },
      )
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Capability validation failed",
      )
    } finally {
      operationLocks.current.package = false
      setPackageBusy(null)
    }
  }

  async function prepareMcp(packageId: string) {
    if (operationLocks.current.package) return
    operationLocks.current.package = true
    setPackageBusy(packageId)
    try {
      const result = await portableCapabilitiesApi.prepareMcp(packageId)
      toast.success("MCP dependencies prepared", {
        description: `${result.prepared.length} server${result.prepared.length === 1 ? "" : "s"} pending review${result.blocked.length ? `; ${result.blocked.length} blocked by policy` : ""}`,
      })
      await Promise.allSettled([mcpServers.mutate(), mcpTools.mutate()])
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "MCP preparation failed",
      )
    } finally {
      operationLocks.current.package = false
      setPackageBusy(null)
    }
  }

  const mcpConnectUrlValid = /^https?:\/\/[^\s/]+/i.test(mcpConnect.url.trim())
  const mcpConnectReady =
    Boolean(mcpConnect.name.trim()) &&
    mcpConnectUrlValid &&
    (mcpConnect.authType === "none" || Boolean(mcpConnect.secret.trim()))

  async function connectMcpServer(event: FormEvent) {
    event.preventDefault()
    if (!mcpConnectReady || operationLocks.current.mcp) return
    operationLocks.current.mcp = true
    setMcpConnectBusy(true)
    try {
      const { server } = await mcpAdminApi.createServer({
        serverName: mcpConnect.name.trim(),
        serverUrl: mcpConnect.url.trim(),
        authType: mcpConnect.authType,
        authConfig:
          mcpConnect.authType === "bearer"
            ? { bearer_token: mcpConnect.secret.trim() }
            : mcpConnect.authType === "api_key"
              ? { api_key: mcpConnect.secret.trim(), header: mcpConnect.header.trim() || "X-API-Key" }
              : undefined,
      })
      setMcpConnectOpen(false)
      setMcpConnect({ name: "", url: "", authType: "none", secret: "", header: "X-API-Key" })
      try {
        const result = await mcpAdminApi.discoverTools(server.id)
        toast.success(`${server.server_name} connected`, {
          description: `${result.count} tool${result.count === 1 ? "" : "s"} found. Grant them to an agent on its page before it can use them.`,
        })
      } catch (error) {
        toast.warning(`${server.server_name} was added, but its tools could not be listed`, {
          description: error instanceof Error ? error.message : "Check the URL and credentials, then use Discover tools.",
        })
      }
      await Promise.allSettled([mcpServers.mutate(), mcpTools.mutate()])
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Could not connect the MCP server")
    } finally {
      operationLocks.current.mcp = false
      setMcpConnectBusy(false)
    }
  }

  async function discoverMcp(serverId: string) {
    if (operationLocks.current.mcp) return
    operationLocks.current.mcp = true
    setMcpBusy(serverId)
    try {
      const result = await mcpAdminApi.discoverTools(serverId)
      toast.success("MCP tools discovered", {
        description: `${result.count} tool${result.count === 1 ? "" : "s"} found. Package tools stay off until you enable them, and an agent can only use a tool after you grant it on the agent's page.`,
      })
      await Promise.allSettled([mcpTools.mutate()])
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "MCP discovery failed",
      )
    } finally {
      operationLocks.current.mcp = false
      setMcpBusy(null)
    }
  }

  async function saveMcpCredentials(server: MCPAdminServer) {
    const values = mcpCredentialInputs[server.id] ?? {
      secret: "",
      header: "X-API-Key",
    }
    if (server.auth_type !== "bearer" && server.auth_type !== "api_key") return
    if (!values.secret.trim()) {
      toast.error(
        server.auth_type === "bearer"
          ? "Enter a bearer token"
          : "Enter an API key",
      )
      return
    }
    if (operationLocks.current.mcp) return
    operationLocks.current.mcp = true
    setMcpBusy(server.id)
    try {
      const result = await mcpAdminApi.configureServerAuth(server.id, {
        authType: server.auth_type,
        authConfig:
          server.auth_type === "bearer"
            ? { bearer_token: values.secret.trim() }
            : {
                api_key: values.secret.trim(),
                header: values.header.trim() || "X-API-Key",
              },
      })
      if (result.credentialsStored !== true)
        throw new Error("The server did not confirm credential storage.")
      setMcpCredentialInputs((current) => ({
        ...current,
        [server.id]: { secret: "", header: values.header || "X-API-Key" },
      }))
      toast.success("MCP credentials stored securely")
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "MCP credential update failed",
      )
    } finally {
      operationLocks.current.mcp = false
      setMcpBusy(null)
    }
  }

  async function setMcpServerEnabled(serverId: string, enabled: boolean) {
    if (operationLocks.current.mcp)
      throw new Error(
        "Another operation is still pending. Try again when it finishes.",
      )
    operationLocks.current.mcp = true
    setMcpBusy(serverId)
    try {
      const result = await mcpAdminApi.patchServer(serverId, enabled)
      if (result.server?.enabled !== enabled)
        throw new Error("The server did not confirm this change.")
      toast.success(enabled ? "MCP server approved" : "MCP server disabled")
      // Disabling a server also disables its tools in the backend. Refresh both
      // views so stale enabled tools are not presented as executable.
      await Promise.allSettled([mcpServers.mutate(), mcpTools.mutate()])
    } finally {
      operationLocks.current.mcp = false
      setMcpBusy(null)
    }
  }

  async function setMcpToolEnabled(toolId: string, enabled: boolean) {
    if (operationLocks.current.mcp)
      throw new Error(
        "Another operation is still pending. Try again when it finishes.",
      )
    operationLocks.current.mcp = true
    setMcpBusy(toolId)
    try {
      const result = await mcpAdminApi.patchTool(toolId, enabled)
      if (result.tool?.enabled !== enabled)
        throw new Error("The server did not confirm this tool state.")
      toast.success(enabled ? "MCP tool enabled" : "MCP tool disabled")
      await Promise.allSettled([mcpTools.mutate()])
    } finally {
      operationLocks.current.mcp = false
      setMcpBusy(null)
    }
  }

  async function syncMarketplace(sourceId: string) {
    if (operationLocks.current.source) return
    operationLocks.current.source = true
    setSourceBusy(sourceId)
    try {
      const result = await portableCapabilitiesApi.syncMarketplace(sourceId)
      toast.success("Capability marketplace synced", {
        description: `${result.sync.ingested} package${result.sync.ingested === 1 ? "" : "s"} staged for review`,
      })
      await Promise.allSettled([
        marketplaces.mutate(),
        packages.mutate(),
        candidates.mutate(),
      ])
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Marketplace sync failed",
      )
    } finally {
      operationLocks.current.source = false
      setSourceBusy(null)
    }
  }

  async function decideCandidate(
    candidateId: string,
    decision: "approve" | "reject",
  ) {
    if (operationLocks.current.package) return
    operationLocks.current.package = true
    setPackageBusy(candidateId)
    try {
      await portableCapabilitiesApi.reviewCandidate(candidateId, { decision })
      toast.success(
        decision === "approve"
          ? "Capability candidate approved"
          : "Capability candidate rejected",
      )
      await candidates.mutate()
    } catch (error) {
      toast.error(
        error instanceof Error ? error.message : "Candidate review failed",
      )
    } finally {
      operationLocks.current.package = false
      setPackageBusy(null)
    }
  }

  async function installCandidate(candidateId: string) {
    if (operationLocks.current.package)
      throw new Error(
        "Another operation is still pending. Try again when it finishes.",
      )
    operationLocks.current.package = true
    setPackageBusy(candidateId)
    try {
      const result = await portableCapabilitiesApi.installCandidate(candidateId)
      if (!result.package?.id)
        throw new Error(
          "No installed package was returned. Refresh the package list before trying again.",
        )
      toast.success("Capability package created", {
        description: `Status: ${plainLabel(result.package.status, "Not reported")}`,
      })
      await Promise.allSettled([candidates.mutate(), packages.mutate()])
    } finally {
      operationLocks.current.package = false
      setPackageBusy(null)
    }
  }

  async function rollbackVersion(packageId: string, versionId: string) {
    if (operationLocks.current.history)
      throw new Error(
        "Another operation is still pending. Try again when it finishes.",
      )
    operationLocks.current.history = true
    setHistoryBusy(versionId)
    try {
      const result = await portableCapabilitiesApi.rollbackVersion(
        packageId,
        versionId,
      )
      toast.success("Capability version restored", {
        description: result.requiresReview
          ? "An admin must review it before use."
          : `Status: ${plainLabel(result.package?.status ?? result.status, "Not reported")}`,
      })
      await Promise.allSettled([packages.mutate(), packageVersions.mutate()])
    } finally {
      operationLocks.current.history = false
      setHistoryBusy(null)
    }
  }
  async function createMarketplaceDraft(item: {
    id?: string
    name: string
    description?: string | null
    source_commit_sha?: string | null
    content_digest?: string | null
    source_uri?: string | null
  }) {
    if (!item.id) return
    const baseSlug =
      item.name
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-+|-+$/g, "")
        .slice(0, 90) || "portable-capability"
    const suffix = item.id.replace(/-/g, "").slice(0, 6).toLowerCase()
    const slug = `${baseSlug}-${suffix}`
    setPackageBusy(item.id)
    try {
      const result = await portableCapabilitiesApi.createMarketplaceDraft(
        item.id,
        {
          slug,
          title: item.name,
          description: item.description || undefined,
        },
      )
      toast.success("Marketplace draft created", {
        description:
          "Review the listing, then submit it.",
      })
      router.push(
        `/marketplace/assets/${encodeURIComponent(result.asset.slug)}`,
      )
    } catch (error) {
      toast.error(
        error instanceof Error
          ? error.message
          : "Could not create Marketplace draft",
      )
    } finally {
      setPackageBusy(null)
    }
  }

  if (adminLoading || !isAdmin) {
    return (
      <AppShell title="Capabilities">
        <div className="grid min-h-[50vh] place-items-center px-4 text-sm text-muted-foreground">
          {adminLoading
            ? "Checking administrator access…"
            : "Redirecting to Marketplace…"}
        </div>
        {decision ? (
          <WorkDecisionDialog
            {...decision}
            onCancel={() => setDecision(null)}
          />
        ) : null}
      </AppShell>
    )
  }

  return (
    <AppShell title="Capabilities">
      <div
        className="bg-[color:var(--g-canvas)] pb-24 [&_[data-slot=button]]:min-h-11 [&_input]:min-h-11"
        data-composition="manage"
      >
        <GravitrePageHeader
          eyebrow="Marketplace"
          title="Capabilities"
          description="Skills, plugins and tool servers your agents can use."
          icon={<Package className="h-5 w-5" />}
          actions={
            <Button onClick={() => setMcpConnectOpen(true)}>
              Connect MCP server
            </Button>
          }
        />

        <div className="mx-auto w-full max-w-6xl space-y-6 px-[var(--np-page-pad-sm)] py-4 sm:px-[var(--np-page-pad)] sm:py-5">
          {[
            { name: "Capability usage", result: usage },
            { name: "Marketplace sources", result: marketplaces },
            { name: "Trusted publishers", result: trustedPublishers },
            { name: "Review candidates", result: candidates },
            { name: "MCP servers", result: mcpServers },
            { name: "MCP tools", result: mcpTools },
            { name: "Native bindings", result: nativeBindings },
          ]
            .filter(({ result }) => result.error)
            .map(({ name, result }) => (
              <WorkSectionErrorCard
                key={name}
                title={`Could not refresh ${name.toLowerCase()}`}
                message="You're seeing the last loaded list."
                onRetry={() => void result.mutate()}
              />
            ))}
          <section className="grid gap-[var(--np-kpi-gap)] sm:grid-cols-2 lg:grid-cols-4">
            <GravitreMetric
              label="Installed capabilities"
              value={packages.data ? packageRows.length : "Not reported"}
              icon={<Package className="h-4 w-4" />}
            />
            <GravitreMetric
              label="Times used in 30 days"
              value={usage.data?.reasoningSelections ?? "Not reported"}
              icon={<CheckCircle2 className="h-4 w-4" />}
            />
            <GravitreMetric
              label="Signed packages"
              value={packages.data ? signed : "Not reported"}
              icon={<ShieldCheck className="h-4 w-4" />}
            />
            <GravitreMetric
              label="Quarantined"
              value={packages.data ? quarantined : "Not reported"}
              icon={<AlertTriangle className="h-4 w-4" />}
            />
          </section>

          {isAdmin ? (
            <div id="mcp-servers" className="scroll-mt-20">
            <GravitreSurface className="p-0">
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-divide px-4 py-3">
                <div className="min-w-0">
                  <h2 className="text-sm font-medium text-foreground">
                    MCP servers
                  </h2>
                  <p className="mt-1 max-w-2xl text-xs text-muted-foreground">
                    Connect an outside MCP server by its URL, or prepare one
                    declared by an installed capability. Servers from a
                    capability start disabled until you approve them and their
                    tools. Either way, an agent can only call a tool after you
                    grant it on that agent&apos;s page.
                  </p>
                </div>
                <Button size="sm" onClick={() => setMcpConnectOpen(true)}>
                  Connect by URL
                </Button>
              </div>
              {portableMcpServers.length === 0 ? (
                <div className="p-4">
                  <GravitreEmpty
                    illustration="moment-focus-time"
                    title="No MCP servers yet"
                    hint="Connect one by URL, or use Prepare MCP on an installed capability that declares remote MCP servers."
                  />
                </div>
              ) : (
                <ul className="divide-y divide-divide">
                  {portableMcpServers.map((server) => {
                    const serverTools = portableMcpTools.filter(
                      (tool) => tool.server_id === server.id,
                    )
                    return (
                      <li key={server.id} className="space-y-3 px-4 py-3">
                        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                          <div className="min-w-0">
                            <p
                              className="break-words text-sm font-medium text-foreground"
                              title={server.server_name}
                            >
                              {server.server_name}
                            </p>
                            <p className="mt-1 break-words text-xs text-muted-foreground">
                              {server.server_url}
                            </p>
                            <p className="mt-1 text-[11px] text-muted-foreground">
                              {plainLabel(server.activation_state, "Waiting for review")} ·{" "}
                              {server.enabled
                                ? "on"
                                : "off"}
                            </p>
                            {server.auth_type !== "none" ? (
                              <div className="mt-2 grid max-w-xl gap-2 sm:grid-cols-[1fr_auto_auto]">
                                <Input
                                  type="password"
                                  autoComplete="off"
                                  value={
                                    mcpCredentialInputs[server.id]?.secret ?? ""
                                  }
                                  onChange={(event) =>
                                    setMcpCredentialInputs((current) => ({
                                      ...current,
                                      [server.id]: {
                                        secret: event.target.value,
                                        header:
                                          current[server.id]?.header ??
                                          "X-API-Key",
                                      },
                                    }))
                                  }
                                  placeholder={
                                    server.auth_type === "bearer"
                                      ? "Bearer token"
                                      : "API key"
                                  }
                                  aria-label={
                                    server.auth_type === "bearer"
                                      ? "MCP bearer token"
                                      : "MCP API key"
                                  }
                                />
                                {server.auth_type === "api_key" ? (
                                  <Input
                                    value={
                                      mcpCredentialInputs[server.id]?.header ??
                                      "X-API-Key"
                                    }
                                    onChange={(event) =>
                                      setMcpCredentialInputs((current) => ({
                                        ...current,
                                        [server.id]: {
                                          secret:
                                            current[server.id]?.secret ?? "",
                                          header: event.target.value,
                                        },
                                      }))
                                    }
                                    placeholder="Header"
                                    aria-label="MCP API key header"
                                  />
                                ) : null}
                                <Button
                                  size="sm"
                                  variant="outline"
                                  disabled={
                                    mcpBusy === server.id ||
                                    !(
                                      mcpCredentialInputs[server.id]?.secret ??
                                      ""
                                    ).trim()
                                  }
                                  onClick={() =>
                                    void saveMcpCredentials(server)
                                  }
                                >
                                  Save credentials
                                </Button>
                              </div>
                            ) : null}
                          </div>
                          <div className="flex shrink-0 flex-wrap gap-1.5">
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={Boolean(mcpBusy)}
                              onClick={() => void discoverMcp(server.id)}
                            >
                              {mcpBusy === server.id
                                ? "Checking…"
                                : "Discover tools"}
                            </Button>
                            <Button
                              size="sm"
                              variant={server.enabled ? "ghost" : "outline"}
                              disabled={
                                mcpBusy === server.id ||
                                (!server.enabled && serverTools.length === 0)
                              }
                              onClick={() =>
                                setDecision({
                                  title: server.enabled
                                    ? "Disable this MCP server?"
                                    : "Approve this MCP server?",
                                  description:
                                    "You choose its tools and approvals separately.",
                                  actionLabel: server.enabled
                                    ? "Disable server"
                                    : "Approve server",
                                  destructive: server.enabled,
                                  onConfirm: () =>
                                    setMcpServerEnabled(
                                      server.id,
                                      !server.enabled,
                                    ),
                                })
                              }
                            >
                              {server.enabled
                                ? "Disable server"
                                : "Approve server"}
                            </Button>
                          </div>
                        </div>
                        {serverTools.length ? (
                          <div className="rounded border border-divide">
                            <ul className="divide-y divide-divide">
                              {serverTools.map((tool) => (
                                <li
                                  key={tool.id}
                                  className="flex min-w-0 flex-col gap-2 px-3 py-2 sm:flex-row sm:items-center sm:justify-between"
                                >
                                  <div className="min-w-0">
                                    <p
                                      className="break-words text-xs font-medium text-foreground"
                                      title={tool.tool_name}
                                    >
                                      {tool.tool_name}
                                    </p>
                                    <p className="mt-0.5 text-[11px] text-muted-foreground">
                                      {plainLabel(tool.capability_tier)} ·{" "}
                                      {tool.requires_approval === true
                                        ? "approval required"
                                        : tool.requires_approval === false
                                          ? "no write approval required"
                                          : "approval policy not reported"}{" "}
                                      · {plainLabel(tool.risk_level, "Not rated").toLowerCase()} risk
                                    </p>
                                  </div>
                                  <Button
                                    size="sm"
                                    variant="ghost"
                                    disabled={
                                      mcpBusy === tool.id ||
                                      (!server.enabled && !tool.enabled)
                                    }
                                    onClick={() =>
                                      setDecision({
                                        title: tool.enabled
                                          ? "Disable this tool?"
                                          : "Enable this tool?",
                                        description: `${tool.tool_name} will be ${tool.enabled ? "disabled" : "enabled"}. The server must be on, and approval rules still apply.`,
                                        actionLabel: tool.enabled
                                          ? "Disable tool"
                                          : "Enable tool",
                                        destructive: tool.enabled,
                                        onConfirm: () =>
                                          setMcpToolEnabled(
                                            tool.id,
                                            !tool.enabled,
                                          ),
                                      })
                                    }
                                  >
                                    {tool.enabled ? "Disable" : "Enable"}
                                  </Button>
                                </li>
                              ))}
                            </ul>
                          </div>
                        ) : null}
                      </li>
                    )
                  })}
                </ul>
              )}
            </GravitreSurface>
            </div>
          ) : null}

          <GravitreSurface>
            <div className="flex flex-col gap-4">
              <div className="flex flex-col gap-3 lg:flex-row lg:items-end lg:justify-between">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-sm font-medium text-foreground">
                      Official skills and plugins
                    </h2>
                    <span className="rounded border border-divide px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">
                      Admin only
                    </span>
                  </div>
                  <p className="mt-1 max-w-3xl text-xs text-muted-foreground">
                    Browse compatible skills and plugins from official OpenAI
                    and Anthropic catalogs. Discovery is read-only; staging
                    sends packages through Gravitre security scanning and the
                    existing admin review queue before anything can be installed
                    or activated.
                  </p>
                </div>
                <div className="w-full lg:max-w-xs">
                  <Label
                    htmlFor="community-capability-search"
                    className="sr-only"
                  >
                    Search community skills
                  </Label>
                  <Input
                    id="community-capability-search"
                    value={communitySearch}
                    onChange={(event) => setCommunitySearch(event.target.value)}
                    placeholder="Search official skills & plugins…"
                    aria-label="Search official skills and plugins"
                  />
                </div>
              </div>

              {communityCatalog.error ? (
                <div className="rounded border border-destructive/30 bg-destructive/5 p-3 text-center text-xs text-destructive">
                  <Illustration name="moment-error" width={130} className="mx-auto mb-3" />
                  The official catalog isn&apos;t available right now. What you installed still works.
                </div>
              ) : (
                <>
                  <div className="grid gap-3 md:grid-cols-2">
                    {(communityCatalog.data?.sources ?? []).map((source) => {
                      const count = (communityCatalog.data?.items ?? []).filter(
                        (item) => item.sourceKey === source.key,
                      ).length
                      return (
                        <div
                          key={source.key}
                          className="min-w-0 rounded border border-divide p-3"
                        >
                          <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                            <div className="min-w-0">
                              <p className="break-words text-sm font-medium text-foreground">
                                {source.name}
                              </p>
                              <p className="mt-1 text-xs text-muted-foreground">
                                {source.publisher} · {count} discovered{" "}
                                {source.kind === "plugin" ? "plugin" : "skill"}
                                {count === 1 ? "" : "s"} · official source
                              </p>
                            </div>
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              disabled={communityBusy === source.key}
                              onClick={() =>
                                void stageCommunitySource(source.key)
                              }
                            >
                              {communityBusy === source.key
                                ? "Sending…"
                                : "Send for review"}
                            </Button>
                          </div>
                        </div>
                      )
                    })}
                  </div>

                  {communityCatalog.isLoading ? (
                    <p className="text-xs text-muted-foreground">
                      Loading official skills and plugins…
                    </p>
                  ) : communityItems.length === 0 ? (
                    <GravitreEmpty
                      illustration="moment-focus-time"
                      title={
                        normalizedCommunitySearch
                          ? "No official skills or plugins match your search"
                          : "No official skills or plugins discovered"
                      }
                      hint="Try again, or add your own catalog below."
                    />
                  ) : (
                    <div className="max-h-[420px] overflow-y-auto rounded border border-divide">
                      <ul className="divide-y divide-divide">
                        {communityItems.slice(0, 200).map((item) => (
                          <li
                            key={item.id}
                            className="flex min-w-0 flex-col gap-1 px-3 py-2.5 sm:flex-row sm:items-center sm:justify-between sm:gap-3"
                          >
                            <div className="min-w-0">
                              <div className="flex flex-wrap items-center gap-2">
                                <p className="break-words text-sm font-medium text-foreground">
                                  {item.name}
                                </p>
                                <span className="rounded border border-divide px-1.5 py-0.5 text-[10px] text-muted-foreground">
                                  {plainLabel(item.kind)}
                                </span>
                                <span className="rounded border border-divide px-1.5 py-0.5 text-[10px] text-muted-foreground">
                                  {item.publisher}
                                </span>
                              </div>
                              <p className="mt-0.5 break-words text-[11px] text-muted-foreground">
                                {item.packagePath}
                              </p>
                            </div>
                            <span className="shrink-0 text-[11px] text-muted-foreground">
                              Review required
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {(communityCatalog.data?.errors ?? []).length ? (
                    <p className="text-[11px] text-warning">
                      Some official sources couldn&apos;t be refreshed.
                    </p>
                  ) : null}
                </>
              )}
            </div>
          </GravitreSurface>

          <GravitreSurface>
            <details>
              <summary className="cursor-pointer text-sm font-medium text-foreground">
                Build your own
              </summary>
              <p className="mt-2 text-xs text-muted-foreground">
                Package a skill, a plugin or a tool server.
              </p>
              {developerKit.data ? (
                <div className="mt-3 grid gap-3 lg:grid-cols-3">
                  <div className="rounded border border-divide p-3">
                    <p className="text-xs font-medium text-foreground">
                      Package format
                    </p>
                    <p className="mt-1 text-[11px] text-muted-foreground">
                      Version {developerKit.data.schemaVersion}
                    </p>
                  </div>
                  <div className="rounded border border-divide p-3">
                    <p className="text-xs font-medium text-foreground">
                      Turning it on
                    </p>
                    <p className="mt-1 text-[11px] text-muted-foreground">
                      {Object.entries(
                        developerKit.data.supportedPortableActivation,
                      )
                        .map(([key, value]) => `${plainLabel(key)}: ${plainLabel(String(value)).toLowerCase()}`)
                        .join(" · ")}
                    </p>
                  </div>
                  <div className="rounded border border-divide p-3">
                    <p className="text-xs font-medium text-foreground">
                      Distribution
                    </p>
                    <p className="mt-1 text-[11px] text-muted-foreground">
                      {Object.entries(developerKit.data.distribution)
                        .filter(([, enabled]) => enabled)
                        .map(([key]) => plainLabel(key))
                        .join(" · ")}
                    </p>
                  </div>
                </div>
              ) : null}
            </details>
          </GravitreSurface>

          {usage.data?.topCapabilities?.length ? (
            <GravitreSurface>
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div>
                  <h2 className="text-sm font-medium text-foreground">
                    Used in the last 30 days
                  </h2>
                  <p className="mt-1 text-xs text-muted-foreground">
                    Prompts and skill contents are not stored.
                  </p>
                </div>
                <div className="flex flex-wrap gap-2 text-xs text-muted-foreground">
                  {usage.data.topCapabilities.slice(0, 5).map((item) => (
                    <span
                      key={item.packageId}
                      className="rounded border border-divide px-2 py-1"
                    >
                      {item.name}: {item.events}
                    </span>
                  ))}
                </div>
              </div>
            </GravitreSurface>
          ) : null}

          <GravitreSurface>
            <div className="grid gap-4 lg:grid-cols-[1fr_auto] lg:items-end">
              <div>
                <h2 className="text-sm font-medium text-foreground">
                  Import a skill or plugin ZIP
                </h2>
                <p className="mt-1 text-xs text-muted-foreground">
                  Gravitre checks the package first. Its scripts don&apos;t run.
                </p>
                <div className="mt-3 max-w-xl">
                  <Label htmlFor="portable-capability-zip">Package ZIP</Label>
                  <Input
                    id="portable-capability-zip"
                    className="mt-1.5"
                    type="file"
                    accept=".zip,application/zip"
                    onChange={(event) => {
                      setZipFile(event.target.files?.[0] ?? null)
                      setZipInspection(null)
                    }}
                  />
                </div>
                <details className="mt-3 max-w-xl rounded border border-divide p-3">
                  <summary className="cursor-pointer text-xs font-medium text-foreground">
                    Signed package verification (optional)
                  </summary>
                  <p className="mt-2 text-xs text-muted-foreground">
                    Add both to check that the package wasn&apos;t changed.
                  </p>
                  <div className="mt-3 space-y-3">
                    <div>
                      <Label htmlFor="portable-capability-signing-key">
                        Publisher public key (PEM)
                      </Label>
                      <Textarea
                        id="portable-capability-signing-key"
                        className="mt-1.5 min-h-24 font-mono text-xs"
                        value={zipSigningPublicKey}
                        onChange={(event) =>
                          setZipSigningPublicKey(event.target.value)
                        }
                        placeholder="-----BEGIN PUBLIC KEY-----"
                      />
                    </div>
                    <div>
                      <Label htmlFor="portable-capability-signature">
                        Signature
                      </Label>
                      <Textarea
                        id="portable-capability-signature"
                        className="mt-1.5 min-h-20 font-mono text-xs"
                        value={zipSignature}
                        onChange={(event) =>
                          setZipSignature(event.target.value)
                        }
                        placeholder="Base64 signature"
                      />
                    </div>
                  </div>
                </details>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  type="button"
                  variant="outline"
                  disabled={!zipFile || zipBusy}
                  onClick={() => void inspectZip()}
                >
                  {zipBusy ? "Inspecting…" : "Inspect"}
                </Button>
                {isAdmin && zipInspection?.installationAllowed ? (
                  <Button
                    type="button"
                    disabled={!zipFile || zipBusy}
                    onClick={() => void installZip()}
                  >
                    {zipBusy ? "Installing…" : "Install"}
                  </Button>
                ) : null}
              </div>
            </div>
            {zipInspection ? (
              <div className="mt-4 rounded border border-divide p-3 text-xs text-muted-foreground">
                <div className="flex flex-wrap gap-x-4 gap-y-1">
                  <span>
                    Format:{" "}
                    {String(
                      zipInspection.inspection.format ?? "unknown",
                    ).replace(/_/g, " ")}
                  </span>
                  <span>
                    License:{" "}
                    {String(
                      zipInspection.inspection.license ?? "Review required",
                    )}
                  </span>
                  <span>
                    Risk:{" "}
                    {riskLabel(
                      String(zipInspection.inspection.risk ?? "unknown"),
                    )}
                  </span>
                  <span>
                    Security:{" "}
                    {riskLabel(
                      String(zipInspection.securityScan?.risk ?? "unknown"),
                    )}
                  </span>
                  <span>{zipInspection.resources.length} resources</span>
                </div>
                <p className="mt-2">
                  {zipInspection.installationAllowed
                    ? "Passed your policy checks."
                    : "Your license or security policy blocks this package."}
                </p>
              </div>
            ) : null}
          </GravitreSurface>

          <section className="grid gap-6 lg:grid-cols-[1.45fr_0.85fr]">
            <GravitreSurface className="p-0">
              <div className="border-b border-divide px-4 py-3">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                  <div>
                    <h2 className="text-sm font-medium text-foreground">
                      Installed
                    </h2>
                    <p className="mt-1 text-xs text-muted-foreground">
                      Skills, plugins and tool servers in your workspace.
                    </p>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {(
                      [
                        "all",
                        "skills",
                        "plugins",
                        "mcp",
                        "connectors",
                        "agents",
                        "plays",
                        "templates",
                        "triggers",
                      ] as CapabilityFilter[]
                    ).map((filter) => (
                      <Button
                        key={filter}
                        type="button"
                        size="sm"
                        variant={
                          capabilityFilter === filter ? "default" : "outline"
                        }
                        onClick={() => setCapabilityFilter(filter)}
                      >
                        {filter === "mcp"
                          ? "MCP"
                          : filter.charAt(0).toUpperCase() + filter.slice(1)}
                      </Button>
                    ))}
                  </div>
                </div>
              </div>
              {packages.error ? (
                <div className="p-4 text-center text-sm text-destructive">
                  <Illustration name="moment-error" width={140} className="mx-auto mb-3" />
                  Could not load installed capabilities.
                </div>
              ) : packageRows.length === 0 ? (
                <div className="p-4">
                  <GravitreEmpty
                    illustration="moment-welcome"
                    title="Nothing installed yet"
                    hint="Installed skills and plugins appear here."
                  />
                </div>
              ) : filteredPackageRows.length === 0 ? (
                <div className="p-4">
                  <GravitreEmpty
                    illustration="moment-focus-time"
                    title="No matching capabilities"
                    hint="Try another capability type filter."
                  />
                </div>
              ) : (
                <ul className="divide-y divide-divide">
                  {filteredPackageRows.map((item) => (
                    <li
                      key={item.id ?? `${item.name}:${item.version ?? ""}`}
                      className="flex min-w-0 flex-col gap-3 px-4 py-3 lg:flex-row lg:items-start lg:justify-between"
                    >
                      <div className="min-w-0 flex-1">
                        <div className="flex min-w-0 flex-wrap items-center gap-2">
                          <p
                            className="min-w-0 break-words text-sm font-medium text-foreground"
                            title={item.name}
                          >
                            {item.name}
                          </p>
                          <span className="rounded border border-divide px-1.5 py-0.5 text-[10px] text-muted-foreground">
                            {(item.package_format ?? "package").replace(
                              /_/g,
                              " ",
                            )}
                          </span>
                          {item.publisher_verified ? (
                            <span className="inline-flex items-center gap-1 text-xs text-success">
                              <CheckCircle2
                                className="h-3.5 w-3.5"
                                aria-hidden
                              />
                              Verified Marketplace publisher
                            </span>
                          ) : item.publisher_trusted ? (
                            <span className="inline-flex items-center gap-1 text-xs text-success">
                              <ShieldCheck
                                className="h-3.5 w-3.5"
                                aria-hidden
                              />
                              Org-trusted publisher
                            </span>
                          ) : item.signature_status === "verified" ? (
                            <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
                              <ShieldCheck
                                className="h-3.5 w-3.5"
                                aria-hidden
                              />
                              Signed package
                            </span>
                          ) : null}
                        </div>
                        <p className="mt-1 text-xs text-muted-foreground">
                          {plainListingText(item.description) || "No description provided."}
                        </p>
                        <p className="mt-1 text-xs text-muted-foreground">
                          License: {item.license ?? "Review required"} · Risk:{" "}
                          {riskLabel(item.risk_level)} · Status:{" "}
                          {plainLabel(item.status, "Installed")}
                        </p>
                        {item.security_scan
                          ? (() => {
                              const summary = securitySummary(
                                item.security_scan,
                              )
                              return (
                                <p className="mt-1 text-[11px] text-muted-foreground">
                                  Security scan: {summary.important}{" "}
                                  high/critical findings · {summary.hosts}{" "}
                                  external hosts · {summary.scopes} scopes ·{" "}
                                  {summary.secrets} secret requirements
                                </p>
                              )
                            })()
                          : null}
                        {item.id && publishValidation[item.id] ? (
                          <div className="mt-2 rounded border border-divide p-2 text-[11px] text-muted-foreground">
                            <p className="font-medium text-foreground">
                              Publishing check:{" "}
                              {publishValidation[item.id].readyForMarketplace
                                ? "ready"
                                : "changes required"}
                            </p>
                            <p className="mt-0.5">
                              {publishValidation[item.id].errorCount} errors ·{" "}
                              {publishValidation[item.id].warningCount} warnings
                              
                            </p>
                            {publishValidation[item.id].checks.some(
                              (check) => !check.passed,
                            ) ? (
                              <ul className="mt-1 list-disc space-y-0.5 pl-4">
                                {publishValidation[item.id].checks
                                  .filter((check) => !check.passed)
                                  .map((check) => (
                                    <li key={check.key}>{check.message}</li>
                                  ))}
                              </ul>
                            ) : null}
                          </div>
                        ) : null}
                      </div>
                      <div className="flex min-w-0 flex-col gap-2 lg:max-w-[min(100%,20rem)] lg:shrink-0 lg:items-end">
                        {item.publisher_name ? (
                          <p className="max-w-full break-words text-[11px] text-muted-foreground">
                            {item.publisher_name}
                          </p>
                        ) : null}
                        {item.content_digest ? (
                          <p className="max-w-full break-words font-mono text-[11px] text-muted-foreground">
                            {item.content_digest}
                          </p>
                        ) : null}
                        {isAdmin && item.id ? (
                          <div className="flex flex-wrap justify-start gap-1 lg:justify-end">
                            {item.status !== "installed" ? (
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={
                                  packageBusy === item.id ||
                                  item.license_policy === "block" ||
                                  item.risk_level === "blocked"
                                }
                                onClick={() =>
                                  setDecision({
                                    title: "Approve this capability?",
                                    description: `${item.name} can be used in your workspace. License and risk checks still apply.`,
                                    actionLabel: "Approve capability",
                                    onConfirm: () =>
                                      reviewPackage(item.id!, "installed"),
                                  })
                                }
                              >
                                Approve
                              </Button>
                            ) : (
                              <Button
                                size="sm"
                                variant="ghost"
                                disabled={Boolean(packageBusy)}
                                onClick={() =>
                                  setDecision({
                                    title: "Quarantine this capability?",
                                    description: `${item.name} can't be used until an admin approves it again. Check the agents and workflows that use it.`,
                                    actionLabel: "Quarantine capability",
                                    destructive: true,
                                    onConfirm: () =>
                                      reviewPackage(item.id!, "quarantined"),
                                  })
                                }
                              >
                                Quarantine
                              </Button>
                            )}
                            {item.status === "installed" ? (
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={Boolean(packageBusy)}
                                onClick={() => void validatePackage(item.id!)}
                              >
                                Validate
                              </Button>
                            ) : null}
                            {item.status === "installed" &&
                            packageHasMcp(item.inspection) ? (
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={Boolean(packageBusy)}
                                onClick={() => void prepareMcp(item.id!)}
                              >
                                Prepare MCP
                              </Button>
                            ) : null}
                            {item.status === "installed" &&
                            canPublishPackage(item) ? (
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={
                                  packageBusy === item.id ||
                                  !publishValidation[item.id]
                                    ?.readyForMarketplace
                                }
                                title={
                                  publishValidation[item.id]
                                    ?.readyForMarketplace
                                    ? "Create a Marketplace draft"
                                    : "Run Validate and fix any problems first"
                                }
                                onClick={() =>
                                  void createMarketplaceDraft(item)
                                }
                              >
                                Publish draft
                              </Button>
                            ) : null}
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={Boolean(packageBusy)}
                              onClick={() =>
                                setHistoryPackageId(
                                  historyPackageId === item.id
                                    ? null
                                    : item.id!,
                                )
                              }
                            >
                              {historyPackageId === item.id
                                ? "Hide history"
                                : "History"}
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={Boolean(packageBusy)}
                              onClick={() =>
                                setDecision({
                                  title: "Disable this capability?",
                                  description: `${item.name} will be turned off. Check the agents and workflows that use it.`,
                                  actionLabel: "Disable capability",
                                  destructive: true,
                                  onConfirm: () =>
                                    reviewPackage(item.id!, "disabled"),
                                })
                              }
                            >
                              Disable
                            </Button>
                          </div>
                        ) : null}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </GravitreSurface>

            <GravitreSurface>
              <div className="mb-4">
                <h2 className="flex items-center gap-2 text-sm font-medium text-foreground">
                  <GitBranch className="h-4 w-4" aria-hidden />
                  Private Git marketplace
                </h2>
                <p className="mt-1 text-xs text-muted-foreground">
                  Add your own GitHub catalog. New packages need approval.
                </p>
              </div>
              <form className="space-y-3" onSubmit={addMarketplace}>
                <div className="space-y-1.5">
                  <Label htmlFor="capability-marketplace-name">Name</Label>
                  <Input
                    id="capability-marketplace-name"
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                    placeholder="Acme capability catalog"
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="capability-marketplace-repo">
                    GitHub repository
                  </Label>
                  <Input
                    id="capability-marketplace-repo"
                    value={repositoryUrl}
                    onChange={(event) => setRepositoryUrl(event.target.value)}
                    placeholder="https://github.com/acme/gravitre-capabilities"
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="capability-marketplace-branch">Branch</Label>
                  <Input
                    id="capability-marketplace-branch"
                    value={branch}
                    onChange={(event) => setBranch(event.target.value)}
                    placeholder="main"
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="capability-marketplace-root">
                    Root path (optional)
                  </Label>
                  <Input
                    id="capability-marketplace-root"
                    value={marketplaceRootPath}
                    onChange={(event) =>
                      setMarketplaceRootPath(event.target.value)
                    }
                    placeholder="capabilities/"
                  />
                  <p className="text-[11px] text-muted-foreground">
                    Limit discovery to a folder in the repository.
                  </p>
                </div>
                <label className="flex cursor-pointer items-start gap-2 rounded border border-divide p-2.5">
                  <input
                    className="mt-0.5 h-4 w-4"
                    type="checkbox"
                    checked={marketplaceAutoSync}
                    onChange={(event) =>
                      setMarketplaceAutoSync(event.target.checked)
                    }
                  />
                  <span>
                    <span className="block text-xs font-medium text-foreground">
                      Auto-sync catalog
                    </span>
                    <span className="block text-[11px] text-muted-foreground">
                      Look for new packages. Each one still needs review.
                    </span>
                  </span>
                </label>
                <Button
                  type="submit"
                  disabled={busy || !name.trim() || !repositoryUrl.trim()}
                >
                  {busy ? "Adding…" : "Add marketplace"}
                </Button>
              </form>

              {marketplaceRows.length ? (
                <div className="mt-5 border-t border-divide pt-4">
                  <p className="mb-2 text-xs font-medium text-muted-foreground">
                    Connected catalogs
                  </p>
                  <ul className="space-y-2">
                    {marketplaceRows.map((source) => (
                      <li
                        key={source.id ?? source.repository_url}
                        className="rounded border border-divide p-2.5"
                      >
                        <p className="text-sm font-medium text-foreground">
                          {source.name}
                        </p>
                        <p className="mt-0.5 break-words text-xs text-muted-foreground">
                          {source.repository_url}
                        </p>
                        <p className="mt-1 text-[11px] text-muted-foreground">
                          {source.branch || "main"} · approval{" "}
                          {source.approval_required === false
                            ? "optional"
                            : "required"}{" "}
                          · {source.status || "active"}
                        </p>
                        {source.last_sync_status ? (
                          <p className="mt-1 text-[11px] text-muted-foreground">
                            Last sync: {source.last_sync_status}
                          </p>
                        ) : null}
                        {isAdmin && source.id ? (
                          <Button
                            className="mt-2"
                            size="sm"
                            variant="outline"
                            disabled={sourceBusy === source.id}
                            onClick={() => void syncMarketplace(source.id!)}
                          >
                            {sourceBusy === source.id ? "Syncing…" : "Sync now"}
                          </Button>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              <div className="mt-5 border-t border-divide pt-4">
                <h3 className="text-xs font-medium text-foreground">
                  Trusted publisher keys
                </h3>
                <p className="mt-1 text-[11px] text-muted-foreground">
                  Packages signed with this key are marked as trusted.
                </p>
                {isAdmin ? (
                  <form
                    className="mt-3 space-y-2"
                    onSubmit={addTrustedPublisher}
                  >
                    <Input
                      value={trustedPublisherName}
                      onChange={(event) =>
                        setTrustedPublisherName(event.target.value)
                      }
                      placeholder="Publisher name"
                      aria-label="Publisher name"
                    />
                    <Textarea
                      value={trustedPublisherKey}
                      onChange={(event) =>
                        setTrustedPublisherKey(event.target.value)
                      }
                      placeholder="-----BEGIN PUBLIC KEY-----"
                      aria-label="Publisher public signing key"
                      rows={4}
                    />
                    <Input
                      value={trustedPublisherMarketplaceSlug}
                      onChange={(event) =>
                        setTrustedPublisherMarketplaceSlug(event.target.value)
                      }
                      placeholder="Publisher web address name (optional)"
                      aria-label="Publisher web address name (optional)"
                    />
                    <Button
                      type="submit"
                      size="sm"
                      variant="outline"
                      disabled={
                        trustBusy ||
                        !trustedPublisherName.trim() ||
                        !trustedPublisherKey.trim()
                      }
                    >
                      {trustBusy ? "Trusting…" : "Trust key"}
                    </Button>
                  </form>
                ) : null}
                {(trustedPublishers.data?.items ?? []).length ? (
                  <ul className="mt-3 space-y-2">
                    {(trustedPublishers.data?.items ?? []).map((publisher) => (
                      <li
                        key={publisher.id}
                        className="rounded border border-divide p-2"
                      >
                        <p className="text-xs font-medium text-foreground">
                          {publisher.publisher_name}
                        </p>
                        <SupportReference ids={{ "Key fingerprint": publisher.key_fingerprint }} />
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            </GravitreSurface>
          </section>

          <GravitreSurface>
            <div className="flex flex-col gap-1">
              <h2 className="text-sm font-medium text-foreground">
                Link to your workspace
              </h2>
              <p className="text-xs text-muted-foreground">
                Link items in a package to agents, plays and workflows you already have. Linking doesn&apos;t run anything.
              </p>
            </div>
            {bindablePackages.length === 0 ? (
              <div className="mt-4">
                <GravitreEmpty
                  illustration="moment-focus-time"
                  title="Nothing to link"
                  hint="Packages that include agents or plays appear here."
                />
              </div>
            ) : (
              <form
                className="mt-4 grid gap-3 lg:grid-cols-4"
                onSubmit={createNativeBinding}
              >
                <div className="space-y-1.5">
                  <Label htmlFor="native-binding-package">Package</Label>
                  <select
                    id="native-binding-package"
                    className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                    value={bindingPackageId ?? ""}
                    onChange={(event) => {
                      const value = event.target.value || null
                      setBindingPackageId(value)
                      setBindingComponentKey("")
                      setBindingTargetType("")
                      setBindingTargetId("")
                    }}
                  >
                    <option value="">Select package</option>
                    {bindablePackages.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="native-binding-component">Component</Label>
                  <select
                    id="native-binding-component"
                    className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                    value={bindingComponentKey}
                    disabled={!bindingPackageId}
                    onChange={(event) => {
                      const value = event.target.value
                      setBindingComponentKey(value)
                      const selected = bindingComponents.find(
                        (row) => `${row.kind}:${row.name}` === value,
                      )
                      setBindingTargetType(
                        selected
                          ? targetTypesForComponent(selected.kind)[0]
                          : "",
                      )
                    }}
                  >
                    <option value="">Select an item</option>
                    {bindingComponents.map((row) => (
                      <option
                        key={`${row.kind}:${row.name}`}
                        value={`${row.kind}:${row.name}`}
                      >
                        {plainLabel(row.kind)} · {row.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="native-binding-target-type">
                    Target type
                  </Label>
                  <select
                    id="native-binding-target-type"
                    className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                    value={bindingTargetType}
                    disabled={!selectedBindingComponent}
                    onChange={(event) =>
                      setBindingTargetType(event.target.value)
                    }
                  >
                    <option value="">Select target</option>
                    {bindingTargetTypes.map((target) => (
                      <option key={target} value={target}>
                        {target.replace(/_/g, " ")}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="native-binding-target-id">
                    Item to link
                  </Label>
                  <div className="flex gap-2">
                    <Input
                      id="native-binding-target-id"
                      value={bindingTargetId}
                      onChange={(event) =>
                        setBindingTargetId(event.target.value)
                      }
                      placeholder="Paste its ID from the address bar"
                      disabled={!bindingTargetType}
                    />
                    {isAdmin ? (
                      <Button
                        type="submit"
                        disabled={
                          bindingBusy ||
                          !bindingPackageId ||
                          !selectedBindingComponent ||
                          !bindingTargetType ||
                          !bindingTargetId.trim()
                        }
                      >
                        Bind
                      </Button>
                    ) : null}
                  </div>
                </div>
              </form>
            )}
            {bindingPackageId && (nativeBindings.data?.items ?? []).length ? (
              <div className="mt-4 border-t border-divide pt-3">
                <p className="mb-2 text-xs font-medium text-muted-foreground">
                  Current links
                </p>
                <ul className="space-y-2">
                  {(nativeBindings.data?.items ?? []).map((binding) => (
                    <li
                      key={binding.id}
                      className="flex flex-col gap-2 rounded border border-divide p-2.5 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="text-xs">
                        <p className="font-medium text-foreground">
                          {plainLabel(binding.component_kind)} · {binding.component_name}
                        </p>
                        <p className="mt-0.5 text-muted-foreground">
                          {plainLabel(binding.target_type)} · {binding.enabled ? "On" : "Off"}
                        </p>
                        <SupportReference ids={{ "Linked to": binding.target_id }} />
                      </div>
                      {isAdmin ? (
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          disabled={bindingBusy}
                          onClick={() =>
                            setDecision({
                              title: "Remove this link?",
                              description: "The item itself is kept.",
                              actionLabel: "Remove link",
                              destructive: true,
                              onConfirm: () => deleteNativeBinding(binding.id),
                            })
                          }
                        >
                          Remove
                        </Button>
                      ) : null}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </GravitreSurface>

          {historyPackageId ? (
            <GravitreSurface className="p-0">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-divide px-4 py-3">
                <div>
                  <h2 className="text-sm font-medium text-foreground">
                    Version history
                  </h2>
                  <p className="mt-1 text-xs text-muted-foreground">
                    Restore an earlier version of this package.
                  </p>
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setHistoryPackageId(null)}
                >
                  Close
                </Button>
              </div>
              {packageVersions.error ? (
                <div className="p-4 text-center text-sm text-destructive">
                  <Illustration name="moment-error" width={130} className="mx-auto mb-3" />
                  Could not load capability versions.
                </div>
              ) : (packageVersions.data?.items ?? []).length === 0 ? (
                <div className="p-4">
                  <GravitreEmpty
                    illustration="moment-focus-time"
                    title="No earlier versions"
                    hint="A version is saved each time you install or update it."
                  />
                </div>
              ) : (
                <ul className="divide-y divide-divide">
                  {(packageVersions.data?.items ?? []).map((version) => (
                    <li
                      key={version.id}
                      className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-foreground">
                          {version.package_version || "Unversioned package"}
                        </p>
                        
                        {version.recorded_at ? (
                          <p className="mt-1 text-[11px] text-muted-foreground">
                            Recorded{" "}
                            {new Date(version.recorded_at).toLocaleString()}
                          </p>
                        ) : null}
                      </div>
                      {isAdmin ? (
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={historyBusy === version.id}
                          onClick={() =>
                            setDecision({
                              title: "Restore this package version?",
                              description: "It may need review before it can be used.",
                              actionLabel: "Restore version",
                              onConfirm: () =>
                                rollbackVersion(historyPackageId, version.id),
                            })
                          }
                        >
                          {historyBusy === version.id
                            ? "Restoring…"
                            : "Rollback"}
                        </Button>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )}
            </GravitreSurface>
          ) : null}


          <GravitreSurface className="p-0">
            <div className="flex flex-wrap items-start justify-between gap-4 border-b border-divide px-4 py-3">
              <div>
                <h2 className="text-sm font-medium text-foreground">
                  Waiting for review
                </h2>
                <p className="mt-1 text-xs text-muted-foreground">
                  Approve a package before you install it.
                </p>
              </div>
              <span className="text-xs text-muted-foreground">
                {pendingCandidates.length} pending
              </span>
            </div>
            {candidateRows.length === 0 ? (
              <div className="p-4">
                <GravitreEmpty
                  illustration="moment-all-clear"
                  title="Nothing to review"
                  hint="New packages from your catalogs appear here."
                />
              </div>
            ) : (
              <ul className="divide-y divide-divide">
                {candidateRows.map((candidate) => (
                  <li
                    key={candidate.id}
                    className="flex flex-col gap-3 px-4 py-3 sm:flex-row sm:items-start sm:justify-between"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="text-sm font-medium text-foreground">
                          {candidate.name}
                        </p>
                        <span className="rounded border border-divide px-1.5 py-0.5 text-[10px] text-muted-foreground">
                          {candidate.package_format.replace(/_/g, " ")}
                        </span>
                        <span className="text-xs text-muted-foreground">
                          {plainLabel(candidate.status)}
                        </span>
                      </div>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {plainListingText(candidate.description) || "No description provided."}
                      </p>
                      <p className="mt-1 text-[11px] text-muted-foreground">
                        License: {candidate.license ?? "Review required"} ·
                        Risk: {riskLabel(candidate.risk_level)}
                      </p>
                      {candidate.security_scan
                        ? (() => {
                            const summary = securitySummary(
                              candidate.security_scan,
                            )
                            return (
                              <p className="mt-1 text-[11px] text-muted-foreground">
                                Security scan: {summary.important} high/critical
                                findings · {summary.hosts} external hosts ·{" "}
                                {summary.scopes} scopes · {summary.secrets}{" "}
                                secret requirements
                              </p>
                            )
                          })()
                        : null}
                    </div>
                    {isAdmin ? (
                      <div className="flex shrink-0 flex-wrap gap-1.5">
                        {candidate.status === "pending_review" ? (
                          <>
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={
                                packageBusy === candidate.id ||
                                candidate.license_policy === "block" ||
                                candidate.risk_level === "blocked"
                              }
                              onClick={() =>
                                void decideCandidate(candidate.id, "approve")
                              }
                            >
                              Approve
                            </Button>
                            <Button
                              size="sm"
                              variant="ghost"
                              disabled={packageBusy === candidate.id}
                              onClick={() =>
                                void decideCandidate(candidate.id, "reject")
                              }
                            >
                              Reject
                            </Button>
                          </>
                        ) : null}
                        {candidate.status === "approved" ? (
                          <Button
                            size="sm"
                            disabled={packageBusy === candidate.id}
                            onClick={() =>
                              setDecision({
                                title: "Install this package?",
                                description:
                                  "You turn on its tools separately.",
                                actionLabel: "Install package",
                                onConfirm: () => installCandidate(candidate.id),
                              })
                            }
                          >
                            {packageBusy === candidate.id
                              ? "Installing…"
                              : "Install"}
                          </Button>
                        ) : null}
                      </div>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </GravitreSurface>
        </div>
      </div>
      <Dialog open={mcpConnectOpen} onOpenChange={(open) => !mcpConnectBusy && setMcpConnectOpen(open)}>
        <DialogContent>
          <form onSubmit={(event) => void connectMcpServer(event)} className="space-y-4">
            <DialogHeader>
              <DialogTitle>Connect an MCP server</DialogTitle>
              <DialogDescription>
                The server must be reachable on the internet.
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-1.5">
              <Label htmlFor="mcp-connect-name">Name</Label>
              <Input
                id="mcp-connect-name"
                value={mcpConnect.name}
                onChange={(event) => setMcpConnect((c) => ({ ...c, name: event.target.value }))}
                placeholder="Acme docs"
                autoComplete="off"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="mcp-connect-url">Server URL</Label>
              <Input
                id="mcp-connect-url"
                type="url"
                inputMode="url"
                value={mcpConnect.url}
                onChange={(event) => setMcpConnect((c) => ({ ...c, url: event.target.value }))}
                placeholder="https://mcp.example.com/mcp"
                autoComplete="off"
                aria-invalid={Boolean(mcpConnect.url.trim()) && !mcpConnectUrlValid}
              />
              {mcpConnect.url.trim() && !mcpConnectUrlValid ? (
                <p className="text-xs text-destructive">Enter a full http(s) URL.</p>
              ) : null}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="mcp-connect-auth">Authentication</Label>
              <select
                id="mcp-connect-auth"
                className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                value={mcpConnect.authType}
                onChange={(event) =>
                  setMcpConnect((c) => ({
                    ...c,
                    authType: event.target.value as "none" | "bearer" | "api_key",
                  }))
                }
              >
                <option value="none">None</option>
                <option value="bearer">Bearer token</option>
                <option value="api_key">API key header</option>
              </select>
            </div>
            {mcpConnect.authType !== "none" ? (
              <div className={mcpConnect.authType === "api_key" ? "grid gap-3 sm:grid-cols-[1fr_10rem]" : ""}>
                <div className="space-y-1.5">
                  <Label htmlFor="mcp-connect-secret">
                    {mcpConnect.authType === "bearer" ? "Bearer token" : "API key"}
                  </Label>
                  <Input
                    id="mcp-connect-secret"
                    type="password"
                    autoComplete="off"
                    value={mcpConnect.secret}
                    onChange={(event) => setMcpConnect((c) => ({ ...c, secret: event.target.value }))}
                  />
                </div>
                {mcpConnect.authType === "api_key" ? (
                  <div className="space-y-1.5">
                    <Label htmlFor="mcp-connect-header">Header</Label>
                    <Input
                      id="mcp-connect-header"
                      value={mcpConnect.header}
                      onChange={(event) => setMcpConnect((c) => ({ ...c, header: event.target.value }))}
                      autoComplete="off"
                    />
                  </div>
                ) : null}
              </div>
            ) : null}
            <p className="text-xs text-muted-foreground">
              Credentials are stored encrypted. After connecting, Gravitre lists the server&apos;s tools. Grant the
              ones you want on each agent&apos;s page.
            </p>
            <DialogFooter>
              <Button type="button" variant="outline" disabled={mcpConnectBusy} onClick={() => setMcpConnectOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={!mcpConnectReady || mcpConnectBusy}>
                {mcpConnectBusy ? "Connecting…" : "Connect"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
      {decision ? (
        <WorkDecisionDialog {...decision} onCancel={() => setDecision(null)} />
      ) : null}
    </AppShell>
  )
}
