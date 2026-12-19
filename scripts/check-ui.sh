#!/usr/bin/env bash
# Called by check.sh. Only inspect the UI snapshot about to be committed.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
ui=src/ocrmaker/ui
git diff --cached --quiet -- "$ui" && exit 0
snapshot=$(mktemp -d)
trap 'rm -rf -- "$snapshot"' EXIT
git ls-files -z -- "$ui" | git checkout-index --stdin -z --prefix="$snapshot/"
[[ -d $snapshot/$ui ]] || exit 0
echo "Impeccable · kontrola připravených změn GUI"
status=0
.agents/skills/impeccable/scripts/impeccable detect "$snapshot/$ui" || status=$?
case $status in
  0) ;;
  2) echo "Impeccable upozorňuje na možné problémy v GUI. Commit pokračuje." >&2 ;;
  *) exit "$status" ;;
esac
