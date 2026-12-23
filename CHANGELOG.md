# Changelog

## 0.4.0 — unreleased
- Engine `jidoseal==0.3.0`, OKF Folder Criteria v1.1.0: the scan says which OKF versions a folder meets (v0.2, v0.3), with suggestions for the rest (`okf_versions`), and how many files qualify (`qualifyingFileCount`). The paid tiers' `filesBelow` counts cover the qualifying files only.
- A folder that meets no version, or has fewer than 25 qualifying files, gets no price, and neither request tool sends anything for it. The free certificate goes by the versions met, so a folder that meets v0.3 only can ask for it.
- Both requests also send `okfVersions` (each version, met or not) and `qualifyingFileCount`. No file name or suggestion is sent.
- `jidoseal_trust` says per file whether it meets OKF v0.2 and v0.3 (`okf_versions`), and per folder how many files do not (`files_not_meeting`). `okf_conformant` still reads v0.2 rules 1 and 2 by its own check, so in rare cases, such as a number as the `type`, it can differ from `okf_versions`.
- A plain note with no frontmatter no longer sets a folder's tier to `none`: the tier is that of the lowest file with OKF frontmatter and a `type`. Such notes still lower coverage and the score. A build gate on the folder's tier may therefore pass where it failed before; docs/ci.md now gates on the folder's tier and shows how to keep failing on plain notes.
- Fix: a tagged value that does not fit its tag (`!!bool maybe`, `!!timestamp soon`, an empty `!!int`) is read as text, and a block nested too deeply to read counts as broken. Both used to stop the scan and `jidoseal_trust` with an error.
- README, docs, tool texts and the Claude Code plugin (1.2.0) follow criteria v1.1.0 and the current certificate terms: a certificate is issued on payment and a person reviews it afterwards. The plugin's skill leaves plain notes alone unless you want them counted, and names every fact a request or purchase sends.

## 0.3.2 — 2026-11-23
- Fix: `jidoseal_start_checkout` now also sends `fileCount` (how many files the scan read) and `criteriaVersion` (the rules the scan ran under, `1.0.0`). jidoseal.com's `/api/checkout` now requires both: it refuses a paid certificate for fewer than 25 files, and refuses a scan under any rules but OKF Folder Criteria v1.0.0. Versions 0.3.0 and 0.3.1 don't send these fields, so their paid checkouts are refused with a 400 that says to run `pip install -U jidoseal-mcp`. The paid request now carries twelve fields; the README and the offer text say so. Nothing else changed: same engine pin (`jidoseal==0.2.0`), same criteria (v1.0.0), no new network use.

## 0.3.1 — 2026-11-22
- Fix: `jidoseal_start_checkout` now sends `filesBelowBronze`, `filesBelowSilver` and `filesBelowGold` (counts of files below each tier, from the scan's new `filesBelow`). jidoseal.com's `/api/checkout` requires them and refused every paid checkout from 0.3.0 with a 400 ("missing its per-file tier counts"). The paid request now carries ten fields; the README and the offer text say so. Nothing else changed: same engine pin (`jidoseal==0.2.0`), same criteria (v1.0.0), no new network use.

## 0.3.0 — 2026-11-21
- OKF Folder Criteria v1.0.0 ladder (OKF Certified free, Bronze $349, Silver $599, Gold $999), engine `jidoseal==0.2.0`, free OKF Certified request via `/api/certify-free`.
