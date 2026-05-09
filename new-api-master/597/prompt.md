## Original Task Requirements

Package the project deliverables under these rules:

1. Exclude all environment-dependent folders and files such as `node_modules`, `.venv`, `.net`, and similar artifacts.
2. Exclude runtime cache and IDE files, including `.opencode`, `.codex`, `.vscode`, `__pycache__`, `pytest_cache`, and similar cache directories.
3. Do not include any database dependency files. Database dependencies must be injected by initialization scripts only.
4. Include a `README.md` that clearly documents project functions, startup method, testing steps, and architecture.
5. Name the final zip file `597.zip`.
6. Place project content under the corresponding engineering category folder (for example `fullstack`, `pure_backend`, `mobile_app`).
7. At the same level as the project deliverables, include:
   - `docs/` (related documentation)
   - `prompt.md` (original task requirements)
   - `trajectory.json` (converted conversation trajectory); if multiple trajectories exist, place all in `sessions/`
   - `questions.md` (issues encountered with AI during development)
8. Keep the original directory structure intact.
9. Ensure no Chinese characters appear in any filenames or file content.
10. Retain only code-related session JSONL files and their corresponding folders; remove non-code-related sessions.

Then compress all cleaned and organized content into `597.zip` for upload.
