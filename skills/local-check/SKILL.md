---
name: local-check
description: Verifies build, automated tests, local server startup, one read-only fetch check, and reports pass or fail for each step.
---

# local-check Skill

## Steps
1. **Build:** Verify Python syntax and imports for `src/` (for example `python -m compileall src` and `python -c "import src.server"`). Install dependencies first with `pip install -r requirements.txt` if imports fail with `ModuleNotFoundError`.
2. **Test:** Run `python -m pytest -q` offline; tests must use mocks/fixtures only and never need API keys.
3. **Server Start:** Verify the MCP server module starts cleanly over `stdio`.
4. **Read-Only Fetch:** Run one read-only metadata/similarity check using a mock or fixture provider.
5. **Report:** Output explicit `PASS` or `FAIL` for each of the 5 steps.

## Related notes
- [[github-actions-ci-setup]]: the same build, test and offline checks that CI runs.
- [[sqlite-fixture-caching]]: why step 4 uses fixtures or mocks instead of the live API.
