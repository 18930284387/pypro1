# AI-Related Issues During Development

1. Reviewer dropdown interaction on Create Review page
- Issue: Reviewer selection could not be reliably used, which blocked review submission.
- Resolution: Updated form structure and event binding for trainee-reviewer sync, and added backend fallback resolution for instructor ID.

2. Submission robustness for reviewer value
- Issue: Empty or missing reviewer value in the request caused create-review failures.
- Resolution: Backend now resolves instructor ID from explicit input, hidden fallback value, or trainee assignment.

3. Regression confidence
- Issue: Needed to ensure the fix does not break review creation workflows.
- Resolution: Added and passed a targeted regression test for create-review behavior when reviewer dropdown value is missing.
