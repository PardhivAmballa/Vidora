---
name: brain-refine
description: Organizes Obsidian Second Brain notes into PARA folders, merges duplicate notes, repairs broken wikilinks, and logs maintenance actions.
---

# brain-refine Skill

## Purpose
Keeps the project's Obsidian Second Brain (`brain/`) clean, well-structured under the PARA methodology (`inbox/`, `projects/`, `areas/`, `resources/`, `archive/`), and connected with valid `[[wikilinks]]`.

## Workflow Instructions
1. **Triage Inbox & PARA Placement:** Inspect `brain/inbox/` and move notes into the appropriate PARA folder (`projects/`, `areas/`, `resources/`, or `archive/`) based on scope and lifecycle stage.
2. **Deduplicate & Consolidate:** Identify overlapping or duplicate notes covering the same topic and merge them cleanly while preserving requirement IDs, issue/PR references, and key findings.
3. **Repair Wikilinks & Index:** Verify internal `[[wikilinks]]` across notes and update `brain/index.md` so active topics and core resources remain discoverable without broken links.
4. **Log Refinement Run:** Record what was organized, merged, or repaired in `brain/log.md` before opening a pull request for review.

## Related notes
- [[para-knowledge-management]]: PARA placement rules used to move notes out of the inbox.
- [[adr-governance-workflow]]: link and traceability conventions that refinement must keep intact.
