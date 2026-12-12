#!/usr/bin/env bash
set -u
mkdir -p $SCRATCH/desktop-shots
cd /home/user/gravitre-saas-backend
Xvfb :77 -screen 0 1400x900x24 >/dev/null 2>&1 & XV=$!
export DISPLAY=:77
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy GLOBAL_AGENT_HTTP_PROXY
export HTTP_PROXY=http://127.0.0.1:18999 HTTPS_PROXY=http://127.0.0.1:18999 http_proxy=http://127.0.0.1:18999 https_proxy=http://127.0.0.1:18999
export NO_PROXY=qa-web.gravitre.app,qa-api.gravitre.app,localhost,127.0.0.1 no_proxy=qa-web.gravitre.app,qa-api.gravitre.app,localhost,127.0.0.1
export BROWSER=$SCRATCH/capture-browser.sh NODE_EXTRA_CA_CERTS=$SCRATCH/qa-tls/ca.crt
export QA_APP_BINARY=/usr/bin/gravitre-desktop-qa MSP_LOCAL_CONFIG=$MSP_STACK/config/local.json OPENED_URLS_LOG=$SCRATCH/desktop-opened-urls.log
export EVIDENCE_OUT=$SCRATCH/desktop-continuity.json SHOTS_DIR=$SCRATCH/desktop-shots PW_CHROMIUM_PATH=/opt/pw-browsers/chromium-1243/chrome-linux64/chrome
dbus-run-session -- bash -c "/root/.cargo/bin/tauri-driver --native-driver /usr/bin/WebKitWebDriver > $SCRATCH/tauri-driver.log 2>&1 & TD=\$!; sleep 3; node docs/delivery/integration-m1-objective-journey/desktop/desktop-web-continuity.mjs > $SCRATCH/desktop-run.log 2>&1; echo NODE_EXIT \$? >> $SCRATCH/desktop-run.log; kill \$TD; pkill -x gravitre-desktop-; true"
kill $XV
