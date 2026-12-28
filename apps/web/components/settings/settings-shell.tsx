"use client"

import React, { useEffect, useId, useRef, useState } from "react"
import Link from "next/link"
import { Search } from "lucide-react"
import {
  ADMIN_ONLY_SETTINGS_SECTIONS,
  SETTINGS_GROUPS,
  SETTINGS_SECTIONS,
  settingsGroupLabel,
  settingsSectionsForGroup,
  type SettingsGroup,
  type SettingsSectionId,
} from "@/lib/settings-sections"
import { SetHeader } from "./settings-kit"
import "./settings-v5.css"
import "./settings-kit.css"

/** Sections in a group whose title, id or group name matches the search text. */
function matchingSections(group: SettingsGroup, isAdmin: boolean, query: string) {
  const needle = query.trim().toLowerCase()
  const sections = settingsSectionsForGroup(group, isAdmin)
  if (!needle) return sections
  return sections.filter((section) =>
    `${section.title} ${section.id} ${settingsGroupLabel(group)}`.toLowerCase().includes(needle),
  )
}

function SettingsFind({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const id = useId()
  return (
    <div className="gs-find">
      <Search size={16} aria-hidden />
      <label htmlFor={id} className="sr-only">
        Find a setting
      </label>
      <input
        id={id}
        type="search"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Escape" && value) {
            event.preventDefault()
            onChange("")
          }
        }}
        placeholder="Find a setting"
      />
    </div>
  )
}

function SettingsNavGroups({
  isAdmin,
  query,
  activeSection,
  onSectionChange,
  onNavigate,
}: {
  isAdmin: boolean
  query: string
  activeSection: SettingsSectionId
  onSectionChange?: (section: SettingsSectionId) => void
  onNavigate?: () => void
}) {
  const groups = SETTINGS_GROUPS.filter((group) => !group.locked || isAdmin)
    .map((group) => ({ group, sections: matchingSections(group.id, isAdmin, query) }))
    .filter((row) => row.sections.length > 0)
  if (groups.length === 0) {
    return (
      <p role="status" className="gs-nav-empty">
        No settings match &ldquo;{query.trim()}&rdquo;.
      </p>
    )
  }
  return (
    <>
      {groups.map(({ group, sections }) => (
        <div key={group.id} className="gs-group">
          <span className="gs-group-label">
            {group.label}
            {group.hint ? <span className="gs-group-hint">{group.hint}</span> : null}
          </span>
          {sections.map((section) => (
            <SettingsNavItem
              key={section.id}
              section={section}
              activeSection={activeSection}
              onSectionChange={onSectionChange}
              onNavigate={onNavigate}
            />
          ))}
        </div>
      ))}
    </>
  )
}

interface SettingsShellProps {
  activeSection: SettingsSectionId
  onSectionChange?: (section: SettingsSectionId) => void
  isAdmin: boolean
  /** Hide the default title block (page supplies its own hero). */
  hideHeader?: boolean
  /** Buttons on the right of the page header. */
  actions?: React.ReactNode
  /** Override the section's title, description or "Settings / Group" crumb. */
  title?: React.ReactNode
  description?: React.ReactNode
  crumb?: React.ReactNode
  children: React.ReactNode
}

/** Hero scene for the pages that use this header. Governance pages draw their own hero below it. */
const SECTION_ART: Partial<Record<SettingsSectionId, string>> = {
  organization: "market-product",
  organizations: "settings-organizations",
  branding: "market-campaigns",
  webhooks: "spot-connectors",
  clients: "market-new-customers",
  federation: "moment-team-meeting",
  enterprise: "spot-reports",
}

/** "Settings / Workspace". */
function crumbFor(group: SettingsGroup | undefined): string {
  if (!group) return "Settings"
  return `Settings / ${settingsGroupLabel(group)}`
}

export function SettingsShell({
  activeSection,
  onSectionChange,
  isAdmin,
  hideHeader,
  actions,
  title,
  description,
  crumb,
  children,
}: SettingsShellProps) {
  const [query, setQuery] = useState("")
  const activeMeta = SETTINGS_SECTIONS.find((section) => section.id === activeSection)
  const crumbText = crumb ?? crumbFor(activeMeta?.group)
  const heading = title ?? activeMeta?.title
  const lede = description ?? activeMeta?.description

  return (
    <div className="st5 gv-set relative h-full min-h-0 overflow-auto">
      <div className="gs-wrap">
        <aside className="gs-nav hidden lg:block" aria-label="Settings">
          <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
            <div className="gs-nav-head">
              <b>Settings</b>
              <span>Organization and workspace</span>
            </div>
            <SettingsFind value={query} onChange={setQuery} />
            <nav aria-label="Settings sections" className="gs-nav-groups">
              <SettingsNavGroups
                isAdmin={isAdmin}
                query={query}
                activeSection={activeSection}
                onSectionChange={onSectionChange}
              />
            </nav>
          </div>
        </aside>

        <main className="gs-main">
          <SettingsPills isAdmin={isAdmin} activeSection={activeSection} onSectionChange={onSectionChange} />
          {!hideHeader ? (
            <SetHeader
              crumb={crumbText}
              title={heading}
              description={lede}
              actions={actions}
              art={SECTION_ART[activeSection]}
            />
          ) : null}
          {children}
        </main>
      </div>
    </div>
  )
}

/** iPad and phone: every section as one scrolling row of pills, the current one kept in view. */
function SettingsPills({
  isAdmin,
  activeSection,
  onSectionChange,
}: {
  isAdmin: boolean
  activeSection: SettingsSectionId
  onSectionChange?: (section: SettingsSectionId) => void
}) {
  const row = useRef<HTMLElement>(null)
  useEffect(() => {
    // Scroll only the row (not the page) so the current pill sits in the middle.
    const nav = row.current
    const current = nav?.querySelector<HTMLElement>('[aria-current="page"]')
    if (!nav || !current) return
    const box = current.getBoundingClientRect()
    nav.scrollLeft += box.left + box.width / 2 - (nav.getBoundingClientRect().left + nav.clientWidth / 2)
  }, [activeSection, isAdmin])
  const sections = SETTINGS_GROUPS.filter((group) => !group.locked || isAdmin).flatMap((group) =>
    settingsSectionsForGroup(group.id, isAdmin),
  )
  return (
    <nav ref={row} aria-label="Settings sections" className="gs-pills">
      {sections.map((section) => (
        <SettingsNavItem
          key={section.id}
          section={section}
          activeSection={activeSection}
          onSectionChange={onSectionChange}
          pill
        />
      ))}
    </nav>
  )
}

function SettingsNavItem({
  section,
  activeSection,
  onSectionChange,
  onNavigate,
  pill,
}: {
  section: (typeof SETTINGS_SECTIONS)[number]
  activeSection: SettingsSectionId
  onSectionChange?: (section: SettingsSectionId) => void
  onNavigate?: () => void
  pill?: boolean
}) {
  const isActive = activeSection === section.id
  const Icon = section.icon
  const className = pill ? "gs-pill" : "gs-nav-item"
  const body = (
    <>
      {pill ? null : <Icon size={17} strokeWidth={1.8} aria-hidden />}
      <span className="min-w-0 [overflow-wrap:anywhere]">{section.title}</span>
    </>
  )
  if (section.href) {
    return (
      <Link
        href={section.href}
        onClick={onNavigate}
        className={className}
        aria-current={isActive ? "page" : undefined}
      >
        {body}
      </Link>
    )
  }
  return (
    <button
      type="button"
      aria-current={isActive ? "page" : undefined}
      onClick={() => {
        onNavigate?.()
        onSectionChange?.(section.id)
      }}
      className={className}
    >
      {body}
    </button>
  )
}

export function canAccessSettingsSection(section: SettingsSectionId, isAdmin: boolean): boolean {
  if (!ADMIN_ONLY_SETTINGS_SECTIONS.has(section)) return true
  return isAdmin
}
