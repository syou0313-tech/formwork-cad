---
description: 自律デバッグ・修正
---

WORKFLOW: SURGICAL DEBUGGING
Execute this protocol to fix the current error/bug.

Step 1: Error Isolation

If the error trace is not visible, run the command again to capture it.

Analyze the error. Is it a Logic Error, Syntax Error, or Environment Error (Permissions/Path/Network)?

Windows/Docker Check: specifically check if the error is caused by \r\n line endings or missing host.docker.internal config.

Step 2: Hypothesis Generation

Formulate 2 distinct hypotheses.

Select the most likely one based on the "Docker on Windows" premise.

Step 3: Surgical Fix

Apply the fix using diff-fenced.

Constraint: Do not rewrite the entire file unless necessary. Target the specific function.

Step 4: Verification Loop

Run the code/test again.

Success: Report success and update project_state.md.

Failure:

If this is the 1st failure: Try the 2nd hypothesis.

If this is the 2nd failure: STOP IMMEDIATELY.

Output: "Automatic fix failed twice. Please review the error log manually."
