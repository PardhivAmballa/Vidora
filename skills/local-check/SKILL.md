---
name: local-check
description: Verifies build, automated tests, local server startup, one read-only fetch check, and reports pass or fail for each step.
---

# local-check Skill

## Steps
1. **Build:** Verify Python syntax and package/module imports for `src/`.
2. **Test:** Run the automated `pytest` test suite offline.
3. **Server Start:** Verify the MCP server module starts cleanly over `stdio`.
4. **Read-Only Fetch:** Run one read-only metadata/similarity check using a mock or fixture provider.
5. **Report:** Output explicit `PASS` or `FAIL` for each of the 5 steps.
