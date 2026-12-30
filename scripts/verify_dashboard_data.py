"""Compare complete public data trees, including supplemental files."""

import hashlib
import json
from pathlib import Path
import sys


def data_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def verify_dashboard_data(repo: Path, deployed: Path | None = None) -> dict:
    source = data_hashes(repo / "dashboard/public/data")
    for path in (
        repo / "results.csv",
        repo / "results/modal_runs_production/balanced_fix_results.csv",
    ):
        if hashlib.sha256(path.read_bytes()).hexdigest() != source.get(path.name):
            raise ValueError(f"Dashboard data mismatch: {path}")
    report = {"source": source}
    if deployed is not None:
        copied = data_hashes(deployed)
        for name in sorted(source.keys() | copied.keys()):
            if source.get(name) != copied.get(name):
                raise ValueError(f"Dashboard data mismatch: {deployed / name}")
        report["deployed"] = copied
    return report


if __name__ == "__main__":
    print(
        json.dumps(
            verify_dashboard_data(
                Path(__file__).resolve().parents[1], Path(sys.argv[1])
            ),
            indent=2,
        )
    )
