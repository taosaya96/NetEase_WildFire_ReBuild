# WildFire resource path index

[简体中文](README.md) · English · [Project home](../../README.en.md)

Of 144,809 records in 76 BAG archives, 141,398 have paths and 3,411 remain unmapped. This pass mapped 62,729 of the previous 66,140 unresolved records, including 56,571 nonempty asset files.

## Look up an asset

1. Find the archive in [packages.csv](packages.csv). Open the [CSV](records/) in its `index` column. Examples include [heroes](records/char__hero.csv), [the interface](records/gui.csv) and [the castle map](records/universes__eg__castle.csv).
2. Match both the archive and the eight-digit hexadecimal `key`. Import the key as text to preserve leading zeros. Paths in `resource` are relative to the game's `res/` directory. A blank path indicates an unresolved record. The `bytes` column gives the audited file size, including the raw bytes retained for damaged entries.
3. Check `kind` and `basis` before use. Confirm the archive version and file contents against your own copy. Handle directory listings, empty files and damaged records separately.

| Record type | Count |
| --- | ---: |
| Named nonempty assets | 134,988 |
| Located directory and checksum records | 6,327 + 76 |
| Named empty files and damaged records | 4 + 3 |
| [Unmapped](unmapped.csv) nonempty files and directories | 3,178 + 154 |
| Unmapped empty files and zero-key placeholders | 3 + 76 |

All mapped names matched their archive keys. The `basis` column distinguishes earlier mappings (`baseline`), asset and script references (`reference`), matching copies in other archives (`matching-bytes`), texture families (`texture-family`) and names inferred from siblings or naming patterns (`derived-name`). See `method` for the specific evidence. A key match cannot establish original spelling or case. The 6,081 newly located directories retain their raw D4DD listings locally. Their plaintext contents remain unverified. All three damaged records now have paths and still fail the original archive checks.

## Map dependencies

All 1,945 nonzero keys in the [27 map archives](maps.csv) have paths. The 791 chunk and terrain pairs are complete. Navigation configurations reference 200 paths, of which 56 are missing in the corresponding spaces. The [323 unresolved external paths](external-references.csv) include 226 under `area/castle/`. Start with the [19 priority references](priority.csv). Missing dependencies can overlap with unmapped archive records.

The repository provides metadata. Supply your own game files. The index does not change the restore kit or replace project files. This was a static audit. Full map loading, combat and editor saves remain unverified.
