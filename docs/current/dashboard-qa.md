# Dashboard release QA

The public dashboard is at https://policyengine.org/us/taxation-of-benefits-reforms.
Live parity is unverified until a release has its own paired evidence.
The release manifest records the observed live index SHA-256 as the deployment
identifier, the data hashes, export hashes, screenshot checksums and differences.

## Release procedure

1. Build the dashboard. Keep the exported dashboard root and a separate
   snapshot of the deployed dashboard at the URL above. Each must contain
   `index.html`, `_next/` and the complete `data/` tree. Use the deployed
   files as served, including any extra data files. Record the snapshot time
   and origin in the release notes. Never substitute another local build.
2. Install Python Playwright and its Chromium browser with
   `python -m pip install playwright` and `python -m playwright install chromium`.
   From the repository root run
   `python -m scripts.dashboard_qa dashboard/out LIVE_SNAPSHOT NEW_QA_DIR`.
   The script replays each snapshot offline at the public path, one at a time.
3. Inspect each pair of `local-*.png` and `live-*.png` in the evidence directory.
   Check chart labels, baseline selection, totals and layout. Record visual
   differences in the release notes. For every differing data or export hash,
   enter a nonempty explanation under its exact key in `qa.json`'s
   `discrepancies` object. An unexplained difference stops packaging.
4. Run `python scripts/build_release_package.py --qa-dir NEW_QA_DIR`.
   Open the archive's `qa/qa.json` and paired images alongside
   `release_manifest.json`. A local `--no-archive` review without evidence
   is marked unverified.

## Matrix

| Static view | Reforms | Export and axes |
| --- | --- | --- |
| Scheduled benefits | Options 1–5 and 7–12, reverse Roth, tax93, magi100, tax_panel_2005 | All years 2026–2100, including 2026–2035 and 2099–2100 |
| SS solvent | Options 1, 2, 8 and 12 | Same years, including the 2035 transition |

The menu omits option 6. Use dollars and check negative ticks such as
`-$200`. The interface exposes static scores only. The supplemental behavioral
rows in `results.csv` have their own digest in addition to the whole-file hash.
The raw behavioral endpoint input is packaged separately and is outside the
public bundle.

## Data inventory

`dashboard/public/data/` is the publication source, including the panel used
by paper exhibits. Root `results.csv` and the production balanced-fix CSV
must match their public copies byte for byte. The site build compares the
entire copied data tree and writes `dashboard-hashes.json` beside it. There
is no tracked dashboard dist tree or comparison workbook. The Trustees
workbook under `data/sources/` is a source input.
