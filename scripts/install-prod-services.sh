#!/usr/bin/env bash

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=prod-common.sh
source "${SCRIPT_DIR}/prod-common.sh"

mkdir -p "${PROD_HOME}/bin" "${PROD_HOME}/logs" "${HOME}/Library/LaunchAgents"
install -m 700 "${SCRIPT_DIR}/run-prod-service.sh" "${PROD_HOME}/bin/run-service"

DOMAIN="gui/$(id -u)"
for service in backend celery-worker celery-beat frontend; do
  label="com.contexto.${service}"
  plist="${HOME}/Library/LaunchAgents/${label}.plist"
  cat >"${plist}" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${label}</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>${PROD_HOME}/bin/run-service</string>
    <string>${service}</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <dict>
    <key>SuccessfulExit</key>
    <false/>
  </dict>
  <key>ProcessType</key>
  <string>Background</string>
  <key>StandardOutPath</key>
  <string>${PROD_HOME}/logs/${service}.log</string>
  <key>StandardErrorPath</key>
  <string>${PROD_HOME}/logs/${service}.error.log</string>
</dict>
</plist>
EOF
  chmod 600 "${plist}"
  launchctl bootout "${DOMAIN}/${label}" >/dev/null 2>&1 || true
  for attempt in 1 2 3 4 5; do
    if ! launchctl print "${DOMAIN}/${label}" >/dev/null 2>&1; then
      break
    fi
    sleep 1
  done
  launchctl bootstrap "${DOMAIN}" "${plist}"
done

echo "[services][ok] Installed Contexto launch agents"
