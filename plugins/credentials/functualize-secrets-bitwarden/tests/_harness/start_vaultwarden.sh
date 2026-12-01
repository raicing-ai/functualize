#!/usr/bin/env bash
# Start a throwaway Vaultwarden over TLS for the bwpm tests, and print what to
# export. The same server the CI row uses, so a local or QA run matches it.
#
#   tests/_harness/start_vaultwarden.sh <dir> [port]  >> "$GITHUB_ENV"   # CI
#   export $(tests/_harness/start_vaultwarden.sh "$PWD/.vw")               # a shell
#
# <dir> receives a self-signed certificate for localhost. The data volume is a
# tmpfs: stopping the container (`docker stop fz-vaultwarden-bw`) forgets every
# account. Needs docker, openssl and curl. The tests also need the Bitwarden
# CLI: `npm i -g @bitwarden/cli@2026.10.1`.
set -euo pipefail

dir="${1:?usage: start_vaultwarden.sh <dir> [port]}"
port="${2:-8322}"
name="${FUNCTUALIZE_VAULTWARDEN_CONTAINER:-fz-vaultwarden-bw}"
# 1.37.5, pinned by digest: a moving tag must not change what CI measures.
image="vaultwarden/server:1.37.5@sha256:4fe17f415f90087377d37c755e0ea3cf189dcc6794e49cdd2a9adbb4937d9e1f"

mkdir -p "$dir"
dir="$(cd "$dir" && pwd)"
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=localhost" \
    -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
    -keyout "$dir/key.pem" -out "$dir/cert.pem" 2>/dev/null
chmod 644 "$dir/key.pem" "$dir/cert.pem"

docker run -d --rm --name "$name" -p "127.0.0.1:$port:80" --tmpfs /data \
    -v "$dir:/ssl:ro" \
    -e ROCKET_TLS='{certs="/ssl/cert.pem",key="/ssl/key.pem"}' \
    -e SIGNUPS_ALLOWED=true -e SIGNUPS_VERIFY=false \
    -e DOMAIN="https://localhost:$port" \
    "$image" >/dev/null

for _ in $(seq 1 90); do
    curl -sf --cacert "$dir/cert.pem" "https://localhost:$port/alive" >/dev/null && break
    sleep 1
done
curl -sf --cacert "$dir/cert.pem" "https://localhost:$port/alive" >/dev/null

echo "FUNCTUALIZE_BWPM_VAULTWARDEN_URL=https://localhost:$port"
echo "FUNCTUALIZE_BWPM_VAULTWARDEN_CA=$dir/cert.pem"
