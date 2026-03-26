---
description: 堅牢な機能実装
---

WORKFLOW: ROBUST FEATURE IMPLEMENTATION
Follow this strict sequence to implement the requested feature. Do not deviate.

Step 1: Context & Impact Analysis

Read project_state.md to understand the current phase.

Identify related files using grep or ls.

Output a plan that lists exactly which files will be modified and why.

Step 2: Atomic Implementation

Implement the code using the diff-fenced format.

Crucial: Focus on one file at a time to maintain context accuracy.

Ensure all paths are Linux-compatible.

Step 3: Verification (The Gatekeeper)

Immediately after writing code, create and run a temporary test script (e.g., test_feature_temp.py) to verify the specific logic you just added.

Rule: If the test fails, analyze the error (FULL TRACEBACK), fix the code, and retry ONCE.

If it fails twice, STOP and report to the user.

Step 4: Cleanup & State Update

Remove the temporary test script.

Update project_state.md with the completed task and verification result.

Ask the user for the next instruction.
