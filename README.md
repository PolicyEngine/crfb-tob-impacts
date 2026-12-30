# crfb-tob-impacts

Social Security taxation reform analysis with PolicyEngine.

## Reform Modeling Stop Sign

Before any paid CRFB reform Modal launch, read
[`REFORM_MODELING_BIBLE.md`](REFORM_MODELING_BIBLE.md). It points to the
controlling command-center plan and progress ledger. The required production
artifact is a full reform output H5 in durable storage for each `(year, reform)`
cell.

## Quick Start

The quick-start commands below are legacy local-development guidance. They are
not the CRFB reform-modeling relaunch path and must not be used to launch paid
Modal reform work. For reform modeling, use
[`REFORM_MODELING_BIBLE.md`](REFORM_MODELING_BIBLE.md).

```bash
# Setup environment with uv and Python 3.13
uv venv --python 3.13
source .venv/bin/activate
uv pip install -e .

# Aggregate previously approved full-H5 artifacts, then rebuild dashboard data
python scripts/aggregate_reform_full_h5_results.py
python scripts/build_dashboard_results.py

# Run Next dashboard
cd dashboard && bun install && bun run dev
```

## Canonical Reform Pipeline

The active CRFB reform-modeling path is
`modal_batch/reform_full_h5.py::submit_reform_full_h5`. Every paid production
cell must persist a full reform-output H5 plus metadata before any aggregate
table is accepted. These constraints are part of the production contract:

- The dashboard shows static scores. Under the Trustees assumption, benefit-tax
  thresholds stay fixed in nominal dollars. Core income-tax thresholds follow
  statutory indexing through 2034 and switch to wage indexing in 2035.
- Supplemental labor-supply estimates use the same projected datasets for
  thirteen of the fifteen menu reforms and one sensitivity case. Exact years
  are 2026 and 2100, plus 2062 for the Roth swap and the phased Roth swap
  and 2033 for the short phase-in Roth. Between simulations, we linearly
  interpolate each metric's labor-supply/static ratio and apply it to the
  annual static value. If the static metric changes sign within a segment,
  we interpolate the labor-supply values directly.
- OASDI/HI decomposition is an endpoint pass that reuses
  `materialize_tob_revenue_pair`; do not duplicate trust-fund split formulas.
- Long Modal baseline/scoring cells are nonpreemptible, because preemption lost
  prior far-horizon work before it could commit.
- The public result surface is `results.csv` plus
  `dashboard/public/data/results.csv`; those CSVs are derived from the durable
  full-H5 cells, not treated as source artifacts.

## Project Structure

- `src/` - Core Python modules (reforms, calculations)
- `dashboard/` - Next.js current-results dashboard
- `paper/` - Quarto manuscript for citation and formal review
- `data/` - Generated CSV data files
- `tests/` - Test suite

## Deployment

The production site is deployed on Vercel as a combined static build:

- dashboard at `/`
- citable Quarto paper at `/paper/`

When `NEXT_PUBLIC_BASE_PATH` is set, both the dashboard and paper are emitted
under that base path.

Local production-style build:

```bash
python3 -m pip install -e .
cd dashboard && bun install && cd ..
./scripts/build_vercel_site.sh
```

That writes the combined output to `.vercel-site/`.

## Data Generation

Generated dashboard and paper data should come from the canonical reform
pipeline above. Historical local scripts and pinned examples may cite older
PolicyEngine-US versions; do not treat those examples as the active reform
relaunch contract.
