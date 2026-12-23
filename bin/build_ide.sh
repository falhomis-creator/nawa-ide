#!/usr/bin/env bash
# Build the Nawa IDE workspace shell (web/ → web/dist), served by the hub at /ide/.
#   bash bin/build_ide.sh           install dependencies if needed, then type-check and build
#   bash bin/build_ide.sh --check   type-check only
# Dependencies are installed from web/package-lock.json (npm ci), preferring the local npm cache.
set -euo pipefail
cd "$(dirname "$0")/../web"

if ! command -v npm >/dev/null 2>&1; then
  echo "build_ide: npm was not found; install Node.js 20.19 or newer, then run this script again" >&2
  exit 127
fi
# WSL2 often has no working IPv6 route; without this npm can wait on it for a long time.
export NODE_OPTIONS="${NODE_OPTIONS:+$NODE_OPTIONS }--dns-result-order=ipv4first"
export npm_config_audit=false npm_config_fund=false npm_config_update_notifier=false

if [ ! -x node_modules/.bin/vite ] || [ package-lock.json -nt node_modules/.package-lock.json ]; then
  echo "build_ide: installing dependencies (npm ci) ..."
  npm ci --prefer-offline --ignore-scripts --fetch-retries=5 --fetch-timeout=600000 --maxsockets=4
fi

if [ "${1:-}" = "--check" ]; then
  exec npm run --silent typecheck
fi
npm run --silent build
echo "build_ide: built web/dist ($(du -sh dist | cut -f1)); the hub serves it at /ide/"
