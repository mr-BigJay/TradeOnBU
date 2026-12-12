#!/usr/bin/env bash
# Run from the checkout with bash deploy/market-hub.sh [check|activate].
set -euo pipefail
cd "$(dirname "$0")/.."
mode=${1:-check}
[[ "$mode" == check || "$mode" == activate ]] || exit 2
test -f .env
if ! grep -Eq '^FMP_API_KEY=.+$' .env && [[ -z "${FMP_API_KEY:-}" ]]; then
  echo 'Missing FMP_API_KEY in .env' >&2
  exit 1
fi
docker compose up -d --no-deps --build --wait market-hub
docker compose exec -T market-hub python -m app.services.market_preflight
[[ "$mode" == activate ]] || exit 0

rb=(docker compose --env-file "$PWD/.env" -p tradeonbu-rangebreak -f integrations/rangebreak/compose.yaml --profile ema)
running=$("${rb[@]}" ps --services --status running)
workers=()
for service in rangebreak rangebreak-ema; do
  if grep -qx "$service" <<<"$running"; then workers+=("$service"); fi
done
docker compose build tradeonbu sr-scanner trendline-paper
if (( ${#workers[@]} )); then "${rb[@]}" build "${workers[@]}"; fi
# Persist for future Compose invocations. Never overwrite credentials.
if grep -q '^MARKET_HUB=' .env; then
  sed -i 's/^MARKET_HUB=.*/MARKET_HUB=1/' .env
else
  printf '\nMARKET_HUB=1\n' >> .env
fi
export MARKET_HUB=1
docker compose up -d --no-deps --wait tradeonbu
docker compose up -d --no-deps --wait sr-scanner trendline-paper
if (( ${#workers[@]} )); then
  "${rb[@]}" up -d --no-deps --wait "${workers[@]}"
else
  echo "No active RangeBreak workers detected. No new portfolios started."
fi
docker compose ps market-hub tradeonbu sr-scanner trendline-paper
"${rb[@]}" ps
