#!/usr/bin/env bash
# 専用の環境変数だけを読む。鍵を引数や標準出力へ渡さない。
set -euo pipefail
rotation_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONPATH="$rotation_root/backend${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m src.core.key_rotation "$@"
