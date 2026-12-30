# TR2026 taxation of benefits baseline

The 2026 Trustees intermediate projections already incorporate OBBBA.
`ssa_tob_baseline_75year.csv` contains the 2025 base year and 75 annual
projections through 2100. The current-law calibration target uses annual
CMS Hospital Insurance (HI) receipts directly. Neither fund needs a bridge.

## Sources and columns

[`tr2026_sources.manifest.json`](tr2026_sources.manifest.json) records the
source URLs, retrieval dates and SHA-256 hashes. The TOB inputs retrieved
on June 10, 2026 were the [SSA single-year workbook](https://www.ssa.gov/oact/TR/2026/SingleYearTRTables_TR2026.xlsx)
and [CMS expanded tables](https://www.cms.gov/files/zip/2026-expanded-supplementary-tables-figures.zip).
`scripts/extract_tr2026_targets.py` derives `social_security_aux_tr2026.csv`
from those files. The builder reads that extract. Dollar columns are in
nominal billions and shares are fractions.

| CSV columns | Derivation |
| --- | --- |
| `year` | Calendar year in the extract with both fund values present. |
| `taxable_payroll` | SSA VI.G1 OASDI taxable payroll (`taxable_payroll_in_billion_nominal_usd`). |
| `tob_oasdi_billions` | SSA IV.B2 taxation of benefits percentage divided by 100 times VI.G1 payroll, rounded to four decimals (`oasdi_tob_billions_nominal_usd`). |
| `tob_hi_billions` | CMS Medicare Sources of Non-Interest Income, tax on benefits in millions divided by 1,000 (`hi_tob_billions_nominal_usd`). |
| `tob_total_billions` | OASDI plus HI receipts. |
| `oasdi_share`, `hi_share` | Each fund's receipts divided by the total. |
| `current_law_oasdi_billions`, `current_law_hi_billions`, `current_law_total_billions` | Copies of the corresponding fund amounts and total. |
| `oasdi_nominal_delta_billions`, `oasdi_delta_method`, `hi_method` | Fixed at zero, `tr2026_native_current_law` and `current_law`, respectively. |
| `oasdi_source`, `hi_source`, `current_law_source`, `notes` | The builder's Trustees, CMS and current-law labels and explanation of why no bridge applies. |

Absolute HI levels enter the HI and total targets. Allocating a fixed
amount by baseline shares uses only the ratios, which also change if HI
changes while OASDI stays fixed.

## Output
- `ssa_tob_baseline_75year.csv`
  - Generated output baseline used by downstream scripts.
- `ssa_tob_baseline_75year.manifest.json`
  - Records scenario `crfb_tr2026_current_law_tob_75y`, source and builder
    hashes at generation time, and the required CSV SHA-256
    `e85e06cf794a849b23adc42ca44a4b7c9ecefa5935e7f53194db7f6b28c48483`.
  - The saved source manifest hash starts with `da3b1f11`. The current
    source manifest hashes to `21a04c34…`. Both record the same extract
    hash (`bf0ab77f…`). Verify the individual files below.

## Build

Run from the repository root. The default command replaces the CSV and
adjacent manifest. Use `--output` to build a separate copy instead.
The builder rejects the retired `--hi-method` option.

```bash
python3 scripts/build_tob_baseline.py
```

To compare a fresh build with the committed CSV without replacing it, run

```bash
python3 -m pytest -q tests/test_tob_baseline.py
```

## Validation

```bash
python3 scripts/validate_tob_baseline.py
```

Validation checks years, totals, shares, both fund series against the
extract, and the adjacent manifest's scenario and CSV hash contract.
To check every source hash and recompute the fund values from the local
tables, run this read-only check with pandas and openpyxl installed.

```bash
python3 - <<'PY'
import hashlib
import json
from pathlib import Path
import pandas as pd
from scripts.extract_tr2026_targets import extract_hi_tob, extract_ssa_series

for entry in json.loads(Path("data/tr2026_sources.manifest.json").read_text())["files"]:
    path = Path(entry["file"])
    assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"], path

baseline = pd.read_csv("data/ssa_tob_baseline_75year.csv").set_index("year")
ssa = extract_ssa_series().set_index("year")
hi = pd.Series(extract_hi_tob()).loc[ssa.index]
for column, source in [
    ("taxable_payroll", ssa["taxable_payroll_in_billion_nominal_usd"]),
    ("tob_oasdi_billions", ssa["oasdi_tob_billions_nominal_usd"]),
    ("tob_hi_billions", hi),
]:
    pd.testing.assert_series_equal(baseline[column], source, check_names=False, check_exact=True)
PY
```

## Legacy TR2025 sensitivity only

The historical Python function `src.tob_baseline.build_tob_baseline` starts
from `tob_current_law_tr2025.csv` and adds the OASDI changes in
`oasdi_oact_20250805_nominal_delta.csv` (SSA OACT's August 5, 2025 letter,
Table 1b.n). It carries the 2099 nominal delta into 2100.

For 2026–2035, summing `tob_hi_billions` with `current_law` keeps the
TR2025 HI series at $811.963 billion. The provisional
`match_oasdi_pct_change` method multiplies each year's HI by adjusted
OASDI divided by original OASDI, giving $693.995 billion. The difference
of $117.968 billion measures sensitivity to that historical assumption.
The repository records no independent CMS confirmation of the scaling rule. Neither calculation
enters the TR2026 baseline.
