#!/usr/bin/env bash
# Install linux-amd64 CLI tools from GitHub releases, verifying a pinned
# SHA-256 before anything is extracted. Versions and checksums come from the
# environment (set in .github/workflows/ci.yml) so they are reviewed in one place.
#
#   scripts/install-tool.sh kubeconform actionlint
set -euo pipefail

BIN_DIR=${BIN_DIR:-/usr/local/bin}
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

fetch() {  # fetch <url> <sha256> <binary-name-in-archive>
  local url=$1 sha=$2 bin=$3
  curl -fsSL --retry 3 -o "$WORK/archive.tgz" "$url"
  echo "$sha  $WORK/archive.tgz" | sha256sum --check --strict --quiet
  tar -xzf "$WORK/archive.tgz" -C "$WORK" "$bin"
  sudo install -m 0755 "$WORK/$bin" "$BIN_DIR/$bin"
  echo "installed $bin from $url"
}

for tool in "$@"; do
  case "$tool" in
    kubeconform)
      fetch "https://github.com/yannh/kubeconform/releases/download/${KUBECONFORM_VERSION:?}/kubeconform-linux-amd64.tar.gz" \
        "${KUBECONFORM_SHA256:?}" kubeconform
      ;;
    actionlint)
      fetch "https://github.com/rhysd/actionlint/releases/download/v${ACTIONLINT_VERSION:?}/actionlint_${ACTIONLINT_VERSION}_linux_amd64.tar.gz" \
        "${ACTIONLINT_SHA256:?}" actionlint
      ;;
    *)
      echo "unknown tool: $tool" >&2
      exit 2
      ;;
  esac
done
