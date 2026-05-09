## Original Task Prompt

Please package the project deliverables strictly according to the following rules:

1. Do NOT include any environment-dependent content such as `node_modules`, `.venv`, `.net`, etc.
2. Do NOT include any runtime cache or IDE files, including `.opencode`, `.codex`, `.vscode`, `__pycache__`, `pytest_cache`, and similar cache folders.
3. Do NOT package database dependency files. All database dependencies must be injected using initialization scripts.
4. Include a `README.md` that describes project functions, startup steps, testing methods, and architecture.
5. Name the final compressed file as `TASK-597`.
6. Place the project code under the corresponding engineering category, such as `fullstack`, `pure_backend`, `mobile_app`, etc.
7. At the same level as the project deliverables, include:
   - `docs/` (related project documentation)
   - `prompt.md` (original task prompt)
   - `trajectory.json` (converted AI conversation trajectory); if multiple trajectories exist, put all of them into `sessions/`
   - `questions.md` (AI-related issues encountered during development)
8. Keep the original directory structure unchanged.
9. Ensure no Chinese characters exist in any file names or file contents.
10. Only keep code development and debugging related JSONL session files and their corresponding folders; delete non-code-related sessions.

Compress all cleaned content into a zip archive named `TASK-597.zip` for upload.
