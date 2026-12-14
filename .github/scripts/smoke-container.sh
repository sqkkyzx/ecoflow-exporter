#!/usr/bin/env bash
# Run against the locally built image or a pulled platform-specific release digest.
set -euo pipefail
image=${1:?image required}
platform=${2:?platform required}
work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/ecoflow-smoke.XXXXXXXX")
id=
cleanup() {
  if [[ -n "$id" ]]; then
    docker rm -f "$id" >/dev/null || true
  fi
  rm -rf -- "$work"
}
trap cleanup EXIT

run=(docker run --pull=never --platform "$platform")
tls="$work/tls"
mkdir -m 0755 "$tls"
"${run[@]}" --rm --network none --user 0:0 -v "$tls:/run/exporter-tls" "$image" --generate-tls
test "$(stat -c '%u:%g:%a' "$tls/tls.key")" = '10001:10001:600'

for scheme in http https; do
  options=(-d -p 127.0.0.1::9098)
  request=(curl --noproxy '*' --max-time 5 -sS)
  if [[ "$scheme" == https ]]; then
    options+=(-e EXPORTER_TLS_ENABLED=true -v "$tls:/run/exporter-tls:ro")
  fi
  id=$("${run[@]}" "${options[@]}" "$image")
  addr=$(docker port "$id" 9098/tcp)
  if [[ "$scheme" == https ]]; then
    test "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/run/exporter-tls"}}{{.RW}}{{end}}{{end}}' "$id")" = false
    request+=(--cacert "$tls/tls.crt" --resolve "ecoflow-exporter:${addr##*:}:127.0.0.1")
    addr="ecoflow-exporter:${addr##*:}"
  fi
  url="$scheme://$addr"

  # Docker can accept and reset a connection before Python starts listening.
  deadline=$((SECONDS + 45))
  until "${request[@]}" -f "$url/healthz" 2>/dev/null | grep -Fx ok; do
    if [[ "$(docker inspect -f '{{.State.Running}}' "$id")" != true ]] || (( SECONDS >= deadline )); then
      echo "$platform $scheme did not become healthy in time" >&2
      exit 1
    fi
    sleep 1
  done
  "${request[@]}" -f "$url/metrics" > "$work/metrics"
  grep -Fx 'ecoflow_exporter_sessions 0' "$work/metrics"
  grep -Fx 'ecoflow_exporter_account_sessions 0' "$work/metrics"
  grep -Fx 'ecoflow_exporter_mqtt_connections 0' "$work/metrics"
  grep -Ex 'ecoflow_exporter_build_info\{version="[^"]+",revision="(unknown|[0-9a-f]{40})",python_version="[^"]+"\} 1' "$work/metrics"
  if [[ -n "${GITHUB_SHA:-}" ]]; then
    grep -Fq "revision=\"$GITHUB_SHA\"" "$work/metrics"
  fi
  test "$("${request[@]}" -o /dev/null -w '%{http_code}' "$url/readyz")" = 503
  test "$("${request[@]}" -o /dev/null -w '%{http_code}' "$url/probe")" = 401
  docker exec "$id" python exporter.py --healthcheck
  docker stop -t 30 "$id"
  test "$(docker inspect -f '{{.State.ExitCode}}' "$id")" = 0
  docker rm "$id"
  id=
  echo "$platform $scheme smoke test passed"
done
