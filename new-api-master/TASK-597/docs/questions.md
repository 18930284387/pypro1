# Questions and Clarification Records

This document records requirement ambiguities and the decisions used for final packaging.

1. Metadata schema scope
   - Question: Should `metadata.json` keep existing fields or follow the strict user-provided schema only?
   - Decision: Followed the strict schema and used the exact values provided by the user.

2. Original session archive filename
   - Question: Is a specific zip filename required?
   - Decision: Kept a single compressed archive in `original_sessions/` containing original Claude Code project files.

3. Forbidden files cleanup
   - Question: Should cleanup remove only listed examples or all matching cache/runtime artifacts?
   - Decision: Removed all matching forbidden categories (`__pycache__`, `.tmp`, `.ruff_cache`, local DB artifacts).

4. README location
   - Question: Where must project README be placed?
   - Decision: Ensured `README.md` exists in `repo/` as required.

5. Database packaging
   - Question: Can database runtime files be included for convenience?
   - Decision: No database files are packaged; only schema/init scripts are retained.
