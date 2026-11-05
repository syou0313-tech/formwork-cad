#!/usr/bin/env bash
# Run only after root has switched the local frontend. Synthetic browser APIs only.
set -euo pipefail
evidence_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
repo_dir="$(cd -- "$evidence_dir/../../.." && pwd)"
export BASE_URL="${BASE_URL:-http://localhost:3800}"
export RUN_LABEL="${RUN_LABEL:-deployed-human-input-final}"
export SERVED_BUILD_ID="${SERVED_BUILD_ID:-vkn_TbXA8t-MqW8HqyT8y}"
if [[ ! "$RUN_LABEL" =~ ^[a-z0-9-]+$ ]]; then
  printf 'Invalid RUN_LABEL\n' >&2
  exit 2
fi
if [[ -e "$evidence_dir/$RUN_LABEL" || -e "$evidence_dir/browser-$RUN_LABEL.log" ]]; then
  printf 'Evidence exists; choose a fresh RUN_LABEL.\n' >&2
  exit 2
fi
cd -- "$repo_dir"
node "$evidence_dir/input-review-browser.cjs" 2>&1 | tee "$evidence_dir/browser-$RUN_LABEL.log"
