import React from "react"
import ReactDOM from "react-dom/client"
import { getIdentifier } from "@tauri-apps/api/app"
import App from "./App"
import { BUILD_PROFILE } from "./lib/profile"
import { StartupGate } from "./StartupGate"
import "./styles.css"

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <StartupGate profile={BUILD_PROFILE} readIdentifier={getIdentifier}>
      <App />
    </StartupGate>
  </React.StrictMode>,
)
