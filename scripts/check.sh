#!/usr/bin/env bash
# Fast static checks of the working tree, run by the pre-commit hook that ./setup.sh installs:
# pyflakes rules (ruff --select F) over src and tests, and undeclared variables (biome) in the WebUI.
# Linter versions are pinned here; uv and npx cache them after the first run.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

RUFF_VERSION=0.17.6
BIOME_VERSION=2.6.10

uv_version=$(sed -n 's/^OCRMAKER_UV_VERSION=//p' setup.sh)
uv="${XDG_DATA_HOME:-$HOME/.local/share}/ai-ocr-maker/tools/uv-$uv_version/uv"
if [[ ! -x $uv ]]; then
  echo "check.sh: uv $uv_version is missing, run ./setup.sh first." >&2
  exit 1
fi
if ! command -v npx >/dev/null; then
  echo "check.sh: npx (Node.js) is missing, biome cannot run." >&2
  exit 1
fi

if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  scripts/check-ui.sh || echo "Kontrolu Impeccable nelze dokončit. Commit pokračuje." >&2
fi

status=0
"$uv" tool run --quiet "ruff@$RUFF_VERSION" check --quiet --select F src tests || status=1
npx --yes --loglevel=error "@biomejs/biome@$BIOME_VERSION" lint --config-path=scripts --log-level=none src/ocrmaker/ui || status=1
exit $status
