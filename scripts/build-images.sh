#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
profile="${1:-dcode}"
case "$profile" in dcode|claude|pi) ;; *) echo 'Expected dcode, claude or pi' >&2; exit 2 ;; esac
podman info --format '{{.Host.Security.Rootless}}' | grep -qx true
base='docker.io/library/node:24-bookworm-slim'
if [ "$profile" = dcode ]; then base='docker.io/library/python:3.14-slim'; fi
podman pull "$base"
# Resolve mutable base tags once, record the resulting immutable image IDs in the release manifest.
base_id="$(podman image inspect --format '{{.Id}}' "$base")"
image="localhost/dark-factory-$profile:0.1.0"
podman build --build-arg "BASE_IMAGE=$base_id" -f "images/Containerfile.$profile" -t "$image" images
mkdir -p dist/images
podman image inspect "$image" > "dist/images/$profile-manifest.json"
podman save --format oci-archive -o "dist/images/$profile.oci.tar" "$image"
printf 'Built %s\nUse this immutable image ID in your agent profile:\n' "$image"
podman image inspect --format '{{.Id}}' "$image"
