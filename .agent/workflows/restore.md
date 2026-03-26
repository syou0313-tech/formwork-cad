---
description: 緊急復旧：作業内容を破棄(git checkout)し、安全な状態へロールバックします。
---

# Command: Emergency Restore

1. Action
   - Execute `git checkout .` to discard all uncommitted changes.
   - Reset the "# 2. Current Status" in `project_state.md` to:
     [DEBUGGING]
     - Last Action Result: Manual Restore Triggered.

2. Report
   - Inform the user: "System rolled back to the last clean state. Ready to re-analyze."
