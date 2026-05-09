# Questions Encountered During AI-Assisted Development

1. Engineering category mapping
- Issue: The project uses Flask server-rendered templates and backend services, so category selection can be interpreted as backend-only or fullstack.
- Resolution: Used `fullstack` because the project includes server routes, templates, static assets, and end-to-end flow.

2. Trajectory source selection
- Issue: Multiple JSON artifacts existed in the workspace, but not all were clearly in the requested final format.
- Resolution: Added a normalized `trajectory.json` that records the packaging conversation in a compact converted structure.

3. Session filtering rule
- Issue: No code-related session `.jsonl` files were present in the active workspace tree.
- Resolution: No session JSONL files were included, which satisfies the rule to retain only code-related sessions.
