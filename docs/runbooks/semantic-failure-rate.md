# Runbook · Failed answers > 1%

`failed` means an exception escaped the graph (not degraded, not needs_review).
1. App Insights → exceptions for the last hour, grouped by `operation_Name`.
2. Correlate `request_id` from `ask_completed` with the trace.
3. Retrieval outage → the graph should degrade, not fail: file a bug with the trace.
4. If it started after a deploy, roll back by redeploying the previous image (`azd deploy` from the
   previous commit); the app runs one revision and keeps no old ones.
Every user-facing incident gets a postmortem and a regression test.
