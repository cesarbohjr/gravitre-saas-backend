"use client"

import { useEffect, useState } from "react"
import { Loader2 } from "lucide-react"
import { toast } from "./overlays/toast"
import { confirmTrustSafety } from "./overlays/confirm"
import { CopyRow } from "./copy-row"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { ssoApi } from "@/lib/api"
import type { SignInDomain } from "@/types/api"

/** The email domains whose people may sign in through this workspace's provider. Each needs a DNS record as proof. */
export function SignInDomains() {
  const [domains, setDomains] = useState<SignInDomain[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [domain, setDomain] = useState("")
  const [busy, setBusy] = useState<string | null>(null)

  const load = () =>
    ssoApi.domains().then(
      (answer) => {
        setDomains(answer.domains)
        setFailed(false)
      },
      () => setFailed(true)
    )
  useEffect(() => void load(), [])

  const act = async (what: string, does: () => Promise<unknown>, otherwise: string) => {
    setBusy(what)
    try {
      await does()
      await load()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : otherwise)
    } finally {
      setBusy(null)
    }
  }

  const add = () =>
    act(
      "add",
      async () => {
        await ssoApi.addDomain(domain.trim())
        setDomain("")
      },
      "Could not add the domain"
    )

  const check = (one: SignInDomain) =>
    act(
      one.id,
      async () => {
        const checked = await ssoApi.checkDomain(one.id)
        if (checked.verified_at) toast.success(`${one.domain} is verified`)
        else toast.error("The DNS record wasn't found yet. It can take a few hours to appear.")
      },
      "Could not check the domain"
    )

  const remove = async (one: SignInDomain) => {
    const sure = await confirmTrustSafety({
      title: `Remove ${one.domain}?`,
      description: "People with this email domain can no longer sign in through your company.",
      confirmLabel: "Remove domain",
    })
    if (sure) await act(one.id, () => ssoApi.removeDomain(one.id), "Could not remove the domain")
  }

  return (
    <section className="space-y-3" aria-label="Prove your email domains">
      <p className="text-sm font-medium">3. Prove your email domains</p>
      <p className="text-xs text-muted-foreground">
        Only people whose email uses a verified domain can sign in through your company. Keep the DNS record: we check it again from time to time.
      </p>
      {failed ? (
        <div className="flex items-center gap-2">
          <p role="alert" className="text-xs text-danger-text">Your domains could not be loaded.</p>
          <Button variant="outline" className="min-h-11" onClick={() => void load()}>Try again</Button>
        </div>
      ) : null}
      <ul className="space-y-3">
        {(domains ?? []).map((one) => (
          <li key={one.id} className="space-y-3 rounded-md border border-border p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="break-all text-sm font-medium">
                {one.domain} <span className="font-normal text-muted-foreground">{one.verified_at ? "Verified" : "Not verified"}</span>
              </p>
              <Button variant="outline" className="min-h-11 text-destructive" disabled={busy !== null} onClick={() => void remove(one)}>
                Remove<span className="sr-only"> {one.domain}</span>
              </Button>
            </div>
            {one.verified_at ? null : (
              <>
                <CopyRow label="TXT record name" value={one.record_host} />
                <CopyRow label="TXT record value" value={one.record_value} />
                <Button variant="outline" className="min-h-11" disabled={busy !== null} onClick={() => void check(one)}>
                  {busy === one.id ? <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-label="Checking" /> : "Check DNS record"}
                </Button>
              </>
            )}
          </li>
        ))}
      </ul>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(event) => {
          event.preventDefault()
          void add()
        }}
      >
        <div className="min-w-0 flex-1 space-y-2">
          <label htmlFor="sso-domain" className="text-xs font-medium text-muted-foreground">Email domain</label>
          <Input id="sso-domain" value={domain} placeholder="company.com" onChange={(event) => setDomain(event.target.value)} className="min-h-11" />
        </div>
        <Button type="submit" className="min-h-11" disabled={!domain.trim() || busy !== null}>Add domain</Button>
      </form>
    </section>
  )
}
