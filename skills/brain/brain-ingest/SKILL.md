---
name: brain-ingest
description: Ingests research notes or summaries into the Obsidian Second Brain under PARA folders with wikilinks and activity logging.
---

# brain-ingest Skill

## Steps
1. **Classify:** Determine whether the note belongs in `brain/resources/`, `brain/projects/`, `brain/areas/`, or `brain/inbox/`.
2. **Author & Link:** Write clear markdown notes connected via `[[wikilinks]]` and relevant `FR-`/`NFR-`/`ADR-`/`SK-` IDs.
3. **Index & Log:** Update `brain/index.md` if needed and append an entry to `brain/log.md`.

## Related notes
- [[para-knowledge-management]]: where new material belongs in the PARA structure.
- [[adr-governance-workflow]]: how notes are linked to requirements and ADRs.
