// Installed Goal view only. No Next shell, live login or intercepted API responses.
const fs = require("node:fs")
const path = require("node:path")
const { createRequire } = require("node:module")
const assert = require("node:assert/strict")
const { chromium } = require("@playwright/test")
const web = path.resolve(__dirname, "../../apps/web")
const webRequire = createRequire(path.join(web, "package.json"))
const vite = createRequire(webRequire.resolve("vitest")).resolve("vite")
const esbuild = createRequire(vite)("esbuild")
let stage = "bundle"

async function main() {
  const { port, goal, org, token } = JSON.parse(fs.readFileSync(0, "utf8"))
  assert(Number.isInteger(port) && port > 0 && port < 65536)
  const origin = "http://127.0.0.1:" + port
  const files = await esbuild.build({
    absWorkingDir: web, bundle: true, write: false, outdir: "browser-out", jsx: "automatic",
    define: {
      "process.env.NODE_ENV": '"production"',
      "process.env.NEXT_PUBLIC_SUPABASE_URL": JSON.stringify(origin),
      "process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY": '"fixture-anon"',
      "process.env": "{}",
    },
    alias: { "@": web },
    plugins: [{
      name: "omit-navigation-chrome",
      setup(build) {
        build.onResolve({ filter: /^(next\/link|@\/components\/gravitre\/app-shell)$/ },
          args => ({ path: args.path, namespace: "chrome" }))
        build.onLoad({ filter: /.*/, namespace: "chrome" }, () => ({
          contents: "export function AppShell({children}) {return children}; export default AppShell",
        }))
      },
    }],
    stdin: {
      loader: "tsx", resolveDir: web, contents: `
        import { createRoot } from "react-dom/client"
        import { AuthProvider } from "@/lib/auth-context"
        import { supabaseClient } from "@/lib/supabaseClient"
        import { setSelectedOrgInStorage } from "@/lib/org-context"
        import { setSelectedEnvironmentInStorage } from "@/lib/environment-context"
        import { ObjectiveGoalPage } from "@/components/goals/objective-goal-page"
        window.mountGoal = async ({org, token}) => {
          setSelectedOrgInStorage({id:org, name:"Local workspace"})
          setSelectedEnvironmentInStorage("staging")
          const {error} = await supabaseClient.auth.setSession({access_token: token, refresh_token:"fixture-only"})
          if (error) throw new Error("local session refused")
          createRoot(document.getElementById("root")).render(
            <AuthProvider><ObjectiveGoalPage goalId={location.pathname.split("/").pop()} /></AuthProvider>)
        }
      `,
    },
  })
  stage = "launch"
  const browser = await chromium.launch({ headless: true })
  try {
    const page = await browser.newPage({ viewport: {width: 1440, height: 1000} })
    page.setDefaultTimeout(12000)
    const forbidden = []
    page.on("request", req => {
      if (req.method() !== "GET" || new URL(req.url()).origin !== origin) forbidden.push(req.method())
    })
    page.on("pageerror", error => console.error("browser error type", error.name))
    stage = "load component"
    await page.goto(origin + "/goals/" + goal)
    await page.addStyleTag({ content: files.outputFiles.find(f => f.path.endsWith(".css")).text })
    await page.addScriptTag({ content: files.outputFiles.find(f => f.path.endsWith(".js")).text })
    stage = "session and signed progress"
    const progress = page.waitForResponse(res => new URL(res.url()).pathname === "/api/goals/objectives/" + goal + "/progress")
    await page.evaluate(input => window.mountGoal(input), {org, token})
    const response = await progress
    assert.equal(response.status(), 200)
    const data = await response.json()
    assert.equal(data.objectiveId, goal)
    assert.deepEqual([data.metricKey, data.target, data.targetCurrency], ["won_revenue", 12000, "USD"])
    assert.equal(data.measurementsAwaitingVerification, 3)
    assert.equal(data.measurementsClosedWithoutCredit, 3)
    assert.deepEqual(data.planHistory.find(entry => entry.revision === 2), {
      revision: 2, reason: "confirmed_in_run_research_target",
    })
    stage = "visible revision"
    const history = page.locator(".gl-revisions")
    await history.getByText("Plan revised 3 times", { exact:true }).click()
    const entries = history.locator("li")
    await entries.first().waitFor({state:"visible"})
    const visible = {
      history: (await entries.allInnerTexts()).map(t => t.trim()),
      target: await page.locator(".gl-num span").innerText(),
    }
    assert.deepEqual(visible.history, [
      "Revision 4: Scheduled review (current)", "Revision 3: Verified progress was below the target",
      "Revision 2: A reviewer confirmed the proposed target", "Revision 1: First plan",
    ])
    assert.match(visible.target, /^(of|target) \$12,000$/)
    assert.equal(await page.getByText("The current value has reached the target").count(), 0)
    assert.deepEqual(forbidden, [])
    process.stdout.write(JSON.stringify({visible, objectiveId:data.objectiveId, revisionId:data.revisionId,
      planHistory:data.planHistory, steps:data.plan.map(step => step.playKey)}))
  } finally {
    await browser.close()
  }
}

main().catch(error => {
  // Never print auth headers, the session or arbitrary browser responses.
  console.error("Goal browser failed at", stage, error.name)
  if (error.code === "ERR_ASSERTION") console.error("check", error.operator, "at", error.stack.split("\n").find(s => s.includes("at main ")))
  process.exitCode = 1
})
