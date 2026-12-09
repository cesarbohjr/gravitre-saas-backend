#!/usr/bin/env bash
set -euo pipefail
# Run from a trusted checkout of the runner; target is a committed tree only.
if [[ $# != 3 ]]; then echo "Usage: bash scripts/acceptance/run.sh core|voice|nexus|integrated FULL_SHA EVIDENCE_DIR" >&2; exit 2; fi
suite="$1"; sha="$2"; out="$3"
case "$suite" in core|voice|nexus|integrated) ;; *) exit 2;; esac
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || exit 2
command -v docker >/dev/null || { echo "Docker is required"; exit 2; }
root="$(git rev-parse --show-toplevel)"
runner="$root/scripts/acceptance"
[[ "$(git -C "$root" rev-parse "$sha^{commit}")" == "$sha" ]]
mkdir -p "$out"; out="$(cd "$out" && pwd)"
[[ -z "$(ls -A "$out")" ]] || { echo "Evidence directory must be empty"; exit 2; }
context="$(mktemp -d)"
trap 'rm -rf "$context"' EXIT
mkdir "$context/source" "$context/runner"
git -C "$root" archive "$sha" | tar -x -C "$context/source"
if ! (cd "$context/source" && sha256sum --check "$runner/requirements-inputs.sha256"); then
    echo "Target requirements differ from the acceptance lock inputs" >&2
    exit 2
fi
cp "$runner/requirements-linux-amd64.lock" "$context/runner/"
# Do not import local untracked files, host environment variables or credentials.
# Docker build only uses committed sources and the reviewed runner definition.
tag="gravitre-acceptance:${sha:0:12}-$(date +%s)-$$"
docker build --platform linux/amd64 --file "$runner/Dockerfile" --tag "$tag" "$context"
docker image inspect "$tag" --format '{{.Id}}' > "$out/image-id.txt"
(cd "$runner" && sha256sum Dockerfile run.sh entrypoint.py requirements-inputs.sha256 requirements-linux-amd64.lock) \
    > "$out/runner-sha256.txt"
docker run --rm --network none --mount "type=bind,src=$runner/entrypoint.py,dst=/opt/acceptance/entrypoint.py,readonly" --mount "type=bind,src=$out,dst=/evidence" "$tag" "$suite" --source-sha "$sha"
