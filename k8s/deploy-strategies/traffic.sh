#!/usr/bin/env bash
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NS="${NS:-locals}"
EG_NS="${EG_NS:-envoy-gateway-system}"
GATEWAY="${GATEWAY:-locals-gateway}"
LOCAL_PORT="${LOCAL_PORT:-18080}"
RATE="${RATE:-0.2}"
COUNT="${1:-0}"
HEADER="${HEADER:-}"
LOG_FILE="${LOG_FILE:-$HERE/logs/$(TZ=Asia/Yekaterinburg date +%Y%m%d-%H%M%S-%N)-traffic.log}"
GW="http://127.0.0.1:${LOCAL_PORT}/api/v1/health/version"
PF_PID=""
[[ "$COUNT" =~ ^[0-9]+$ ]] || { echo "Число запросов должно быть целым и неотрицательным" >&2; exit 1; }
mkdir -p "$(dirname "$LOG_FILE")"
cleanup() {
  if [[ -n "$PF_PID" ]]; then
    kill "$PF_PID" 2>/dev/null || true
    wait "$PF_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
if ! curl -fsS --max-time 2 "$GW" >/dev/null 2>&1; then
  SVC="$(kubectl get svc -n "$EG_NS" -l "gateway.envoyproxy.io/owning-gateway-namespace=$NS,gateway.envoyproxy.io/owning-gateway-name=$GATEWAY" -o jsonpath='{.items[0].metadata.name}')"
  [[ -n "$SVC" ]] || { echo "Не найден Service Envoy для $NS/$GATEWAY" >&2; exit 1; }
  kubectl port-forward -n "$EG_NS" "svc/$SVC" "${LOCAL_PORT}:80" >"${LOG_FILE%.log}-port-forward.log" 2>&1 &
  PF_PID=$!
  ready=0
  for ((attempt=0; attempt<60; attempt++)); do
    if ! kill -0 "$PF_PID" 2>/dev/null; then
      cat "${LOG_FILE%.log}-port-forward.log" >&2
      exit 1
    fi
    if curl -fsS --max-time 2 "$GW" >/dev/null 2>&1; then ready=1; break; fi
    sleep 0.5
  done
  [[ "$ready" == 1 ]] || { echo "Туннель не готов: $GW" >&2; exit 1; }
fi
headers=()
if [[ -n "$HEADER" ]]; then headers=(-H "$HEADER"); fi
printf 'Трафик: %s | интервал %ss | лог: %s\n' "$GW" "$RATE" "$LOG_FILE"
printf 'Ctrl+C — остановить генератор и только созданный им туннель.\n'
i=0
while :; do
  body="$(curl -sS --max-time 5 -w ' HTTP=%{http_code}' "${headers[@]}" "$GW" 2>&1)" || true
  printf '%s | %s\n' "$(TZ=Asia/Yekaterinburg date '+%Y-%m-%d %H:%M:%S%z')" "$body"
  i=$((i + 1))
  if [[ "$COUNT" -gt 0 && "$i" -ge "$COUNT" ]]; then break; fi
  sleep "$RATE"
done | tee -a "$LOG_FILE"
