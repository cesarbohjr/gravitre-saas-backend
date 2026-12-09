import { useEffect, useRef, useState } from "react"
import { clearPendingSignIn, formatCode, loadPendingSignIn, newSignInCode, savePendingSignIn, type PendingSignIn } from "@companion/session"
import { connectPath } from "../lib/sign-in"

export function SignIn(props: { appBase: string; notice: string | null; openWeb: (url: string) => Promise<boolean> }) {
  const [pending, setPending] = useState<PendingSignIn | null>(() => loadPendingSignIn())
  const [openFailed, setOpenFailed] = useState(false)
  const status = useRef<HTMLParagraphElement>(null)

  useEffect(() => {
    if (props.notice) status.current?.focus()
  }, [props.notice])

  const start = async () => {
    const code = newSignInCode()
    savePendingSignIn(code)
    setPending(loadPendingSignIn())
    setOpenFailed(!(await props.openWeb(`${props.appBase}${connectPath(code)}`)))
  }

  return (
    <main className="screen">
      <h1>Sign in to Gravitre</h1>
      {props.notice ? (
        <p ref={status} tabIndex={-1} role="status" className="note">{props.notice}</p>
      ) : null}
      {pending && !pending.expired ? (
        <>
          <p>Check that your browser shows this code, then authorize this phone there.</p>
          <p className="code" aria-label={`Sign-in code ${pending.code.split("").join(" ")}`}>{formatCode(pending.code)}</p>
          {openFailed ? <p role="status" className="note">Your browser didn't open. Go to {props.appBase}{connectPath(pending.code)} on this phone.</p> : null}
          <button className="btn secondary" onClick={() => { clearPendingSignIn(); setPending(null) }}>Cancel</button>
        </>
      ) : (
        <>
          {pending?.expired ? <p role="status" className="note">That sign-in timed out after 5 minutes.</p> : null}
          <p>You'll finish signing in on gravitre.app in your browser.</p>
          <button className="btn primary" onClick={() => void start()}>Sign in with your browser</button>
        </>
      )}
    </main>
  )
}
