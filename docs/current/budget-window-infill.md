# Budget-window anchor infill — reproducibility record

This record documents the targeted interpolation correction applied to the
published reform panel for the budget-window years, and the exact-version
reproduction it required. It is intentionally explicit about the messy parts:
the published panel is on an older build than the repository head, so the infill
years had to be reproduced from a pinned worktree, validated against the
published cells before being merged.

## Problem

Reforms are scored at exact anchor years (`2026`, `2030`, then every fifth year
`2035`–`2100`) and intermediate years are linearly interpolated. OBBBA's
temporary Schedule 1-A deductions (enhanced senior deduction; tip, overtime, and
auto-loan-interest exclusions) apply through `2028` and lapse in `2029`, and the
SALT cap reverts after `2029`. Linear interpolation across the `2026`→`2030` gap
smears that step. `option7` (repeal the senior deduction only) must fall to ~`$0`
from `2029` because the deduction is already gone from current law, but the
interpolated panel shows it gliding down across `2026`–`2030`, misstating the
budget-window years by up to ~`$11B`. `option4` and `option11` (which also repeal
the senior deduction) carry the same error.

## Fix

Add exact anchors only where the schedule bends:

- **`2028` + `2029`** — bracket the temporary-deduction sunset (end of 2028) and
  the SALT reversion (end of 2029). Applies to all 14 reforms.
- **`option6` `2032` + `2033`** — its employer-payroll-tax inclusion phases in
  annually and caps at `2033`; these bracket that corner.

`option5`, `reverse_roth` (immediate) and `option12` (smooth straight-line ramp)
need no extra anchors. Total infill = 14 × {2028, 2029} + option6 × {2032, 2033}
= **30 cells**.

## Version pins — MUST match the published panel

| Component | Pin |
|---|---|
| populace base | `populace-us-2024-9f1260b-20260611`; HF dataset commit `68be080e70b3`; file sha256 `dc75c0d4fdedd57946db84a8d838dbc5b61a284365c3ce6eb6508b8e81111a4b` (local `data/sources/populace/populace_us_2024.h5`) |
| policyengine-us | `1.700.2` |
| policyengine.py | `4.5.1` (editable; `_worktrees/policyengine-py-crfb-longrun-full` @ `2750c83c`) |
| crfb-tob-impacts | commit `3de8abb6` (NOT head) |

**Why not head.** Head (`a0e58549`) carries commit `3dcdce5`, which added
income-tax calibration ("income guards") to the projection; head builds a
baseline ~12% below the published one ($2,849B vs $3,232B at 2030). It is the
*more* income-tax-accurate successor, but it is not the version the published
panel was built on, so infilling there would create a seam. The infill is a
correction on the existing panel, not a rebuild.

## Reproduction recipe

For current development only, run `uv sync --frozen --python 3.13 --extra dev`
and `.venv/bin/python tests/test_locked_install.py` in the current checkout.
Its lock uses the [US 1.729.0 source archive](https://github.com/PolicyEngine/policyengine-us/archive/180410fe35209fb8201378c1b32dadd38051c342.tar.gz)
with PolicyEngine 4.17.5 and Core 3.27.1.

For infill, start in that checkout with the editable sibling at `2750c83c`
as listed above. Keep certified Core 3.26.1. The
[Core #521 backport](lsr-substitution-fix-provenance.md) is a separate
step for behavioral runs. Use the certified Python directly after setup
to avoid resyncing the unlisted US package from the historical lock.

```bash
# 1. Worktree at the certified commit. Place it UNDER ~/PolicyEngine so the
#    editable ../_worktrees/policyengine-py-... path resolves.
smoke="$PWD/tests/test_locked_install.py"
git worktree add --detach ~/PolicyEngine/crfb-cert 3de8abb681f438b23f6912179a34339a084ee88d
cd ~/PolicyEngine/crfb-cert
uv sync --frozen --python 3.13 --no-install-package policyengine-us
uv pip install --no-deps "policyengine-us @ https://github.com/PolicyEngine/policyengine-us/archive/b587503d0505e8974a3b61f8052b0847ba5a3415.tar.gz"
.venv/bin/python "$smoke" certified

# 2. Build the 4 infill baselines + a 2030 smoke control, on the 9f1260b base.
#    (Run one process per year in parallel; the build is local, not Modal.)
.venv/bin/python scripts/build_v2_projected_datasets.py \
    --years 2030 \
    --base-dataset ~/PolicyEngine/crfb-tob-impacts/data/sources/populace/populace_us_2024.h5 \
    --output-dir projected_datasets_certrepro
# ... repeat for 2028, 2029, 2032, 2033

# 3. BUILD GATE — 2030 baseline income tax must reproduce the published value
#    $3,231.9B to ~0% (observed: 0.00%). If off, the env is wrong; stop.

# 4. SCORING SENTINEL — re-score published-year cells on the rebuilt 2030 baseline
#    and require they reproduce the published impacts to the dollar:
#      option1 -159.411B   option7 0.000B   option8 93.725B   (all observed exact)

# 5. Baseline manifest for the infill years.
.venv/bin/python scripts/build_v2_baseline_manifest.py \
    --dataset-dir projected_datasets_certrepro \
    --run-id crfb-9f1260b-certinfill --created-at 2026-06-25T00:00:00Z \
    --output docs/current/manifests/baseline-dataset-manifest-9f1260b-certinfill.json

# 6. Score the 30 cells via the certified full-H5 worker (src.reform_full_h5_worker
#    .run_reform_full_h5_cell, require_object_store=False), from the worktree, batched.
#    Produces the same full-H5 artifacts the published cells have. Upload to R2
#    (axiom-corpus, crfb/reform_full_h5/<run_prefix>/...) for lineage.

# 7. Re-aggregate results.csv: add 2028/29/32/33 as exact anchors and re-interpolate.
```

## Why the certified worktree end to end (not Modal with head)

The Modal full-H5 image mounts the *current* repository, so a standard Modal run
would score with head's drifted code. For 13 of 14 reforms that drift is cosmetic
(a `conventional`→`behavioral` rename) plus guard/logging changes, but
`reverse_roth`'s payroll-deduction definition changed substantively. Scoring all
30 cells from the pinned worktree removes that open question entirely and produces
identical full-H5 lineage artifacts, while also avoiding the Modal spend.

## Seam gates — observed

- **Build gate.** Rebuilt 2030 baseline income tax `$3,231.9B` vs published
  `$3,231.9B` — `0.00%` deviation.
- **Scoring sentinel @2030.** `option1` `−159.411B`, `option7` `0.000B`,
  `option8` `93.725B` — each equal to the published value to the dollar.
- **Checkable record (added 2026-11-05).** The rebuilt 2030 H5 in
  `baseline-dataset-manifest-9f1260b-certinfill.json` has the same SHA-256
  (`30d92a713cd1…`) as the published 2030 H5 in
  `baseline-dataset-manifest-v2pop.json`, and `tests/test_paper_text.py` checks
  that. We found no saved output from the June sentinel, but the July 17 rescore
  of the same three cells survives
  (`crfb-cert/tmp/sentinel_tp2005/sentinel_tp2005_20260717/`, H5 hashes
  `c4769398be1f…`, `849a779ab105…`, `d384d3bcabe1…`). Summing
  `income_tax × tax_unit_weight` from those H5s in double precision and
  subtracting the published baseline gives impacts within `$1.02` of the
  published rows.

Both gates passing certifies that base, build code, model version, and scoring
code all match the published panel, so the four budget-window anchors sit exactly
on the published trajectory with no discontinuity.

## Distributional infill (2028/2029)

The decile-distribution panel (`dashboard/public/data/distributional.json`) was
extended to the new budget-window anchors too. The main generator
(`scripts/build_distributional_data.py`) only covers the original anchors
(`2026`, `2030`, every fifth year) off the `projected_datasets_v2pop` baselines,
so `2028`/`2029` were regenerated separately from the certinfill artifacts:

- baseline: `crfb-cert/projected_datasets_certrepro/{2028,2029}.h5` + the worker's
  current-law tax-assumption reform (`trustees-2025-core-thresholds-v1`)
- reform output: the 28 certinfill `scenario.h5` household tables
- env: the certified `crfb-cert/.venv` (pe-us `1.700.2`), matching the scenario H5s

`scripts/build_distributional_cliff_infill.py` runs this and writes the per-decile
results, which were merged into `distributional.json` (`anchor_years` becomes
`2026, 2028, 2029, 2030, …`). The cliff is visible in the data: `option7` average
change runs from real negative impacts in `2028` (deduction active) to ≈`$0` in
`2029` (deduction lapsed) — which straight `2026`→`2030` interpolation smeared.
The dashboard year selector offers every year and interpolates between anchors.
