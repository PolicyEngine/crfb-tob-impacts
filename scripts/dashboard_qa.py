"""Run the static dashboard matrix serially on two exported site snapshots."""

import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from scripts.verify_dashboard_data import data_hashes

PUBLIC_URL = "https://policyengine.org/us/taxation-of-benefits-reforms"
REFORMS = [
    *(f"option{i}" for i in range(1, 13) if i != 6),
    "reverse_roth",
    "tax93",
    "magi100",
    "tax_panel_2005",
]
CASES = {
    **{f"{name}-scheduled": name for name in REFORMS},
    **{f"option{i}-solvent": f"option{i}" for i in (1, 2, 8, 12)},
}


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def panel_hashes(data: Path) -> dict[str, str]:
    hashes = data_hashes(data)
    with (data / "results.csv").open(newline="") as file:
        rows = [
            row for row in csv.DictReader(file) if row["scoring_type"] == "behavioral"
        ]
    if not rows:
        raise ValueError("Missing supplemental behavioral rows")
    hashes["behavioral_rows"] = digest(json.dumps(rows, sort_keys=True).encode())
    return hashes


def validate_evidence(directory: Path, public: Path) -> dict:
    report = json.loads((directory / "qa.json").read_text())
    if report.get("public_url") != PUBLIC_URL or not re.fullmatch(
        "[0-9a-f]{64}", report.get("deployment_sha256", "")
    ):
        raise ValueError("Missing public URL or deployment identifier")
    local = panel_hashes(public)
    if report.get("local") != local:
        raise ValueError("Stale local QA evidence")
    live = report["live"]
    if live.keys() != local.keys():
        raise ValueError("Incomplete live dashboard hashes")
    for side in ("local", "live"):
        exports = report["exports"][side]
        if exports.keys() != CASES.keys():
            raise ValueError("Incomplete export matrix")
        for case in CASES:
            name = f"{side}-{case}.png"
            image = (directory / name).read_bytes()
            if not image.startswith(b"\x89PNG\r\n\x1a\n") or digest(image) != report[
                "screenshots"
            ].get(name):
                raise ValueError(f"Invalid screenshot: {name}")
            if not re.fullmatch("[0-9a-f]{64}", exports[case]):
                raise ValueError(f"Invalid export: {case}")
    differences = set()
    for left, right in (
        (local, live),
        (report["exports"]["local"], report["exports"]["live"]),
    ):
        for key, value in left.items():
            if not re.fullmatch("[0-9a-f]{64}", right[key]):
                raise ValueError(f"Invalid live hash: {key}")
            if value != right[key]:
                differences.add(key)
    notes = report["discrepancies"]
    if differences != notes.keys() or not all(
        isinstance(note, str) and note.strip() for note in notes.values()
    ):
        raise ValueError(f"Unexplained QA differences: {sorted(differences)}")
    return report


def capture(browser, root: Path, side: str, directory: Path, report: dict):
    page = browser.new_page(viewport={"width": 1100, "height": 900})

    def serve(route):
        url = route.request.url
        if url.startswith(PUBLIC_URL + "/"):
            relative = urlsplit(url[len(PUBLIC_URL) :]).path.lstrip("/")
            path = (root / (relative or "index.html")).resolve()
            if path.is_relative_to(root) and path.is_file():
                route.fulfill(path=path)
                return
        route.abort()

    page.route("**/*", serve)
    page.goto(PUBLIC_URL + "/")
    selector = page.locator("#mobile-view-select")
    negative = False
    for case, reform in CASES.items():
        selector.select_option(reform)
        solvent = page.get_by_role("radio", name="SS solvent", exact=True)
        if case.endswith("-solvent"):
            solvent.click()
        page.get_by_role("radio", name="$", exact=True).click()
        selected = solvent.is_visible() and solvent.is_checked()
        if selected != case.endswith("-solvent"):
            raise ValueError(f"Wrong baseline: {case}")
        ticks = page.locator(".recharts-yAxis .recharts-cartesian-axis-tick-value")
        ticks.first.wait_for()
        labels = ticks.all_text_contents()
        if not labels or any(
            not re.fullmatch(r"-?\$[\d,]+", label) for label in labels
        ):
            raise ValueError(f"Incorrect negative currency in {case}")
        negative |= any(label.startswith("-$") for label in labels)
        with page.expect_download() as download:
            page.get_by_role("button", name="Export CSV").click()
        if not download.value.suggested_filename.startswith(f"{reform}_static_"):
            raise ValueError(f"Wrong export: {case}")
        content = download.value.path().read_bytes()
        rows = csv.DictReader(io.StringIO(content.decode()))
        if [int(row["Year"]) for row in rows] != list(range(2026, 2101)):
            raise ValueError(f"Incomplete export: {case}")
        report["exports"][side][case] = digest(content)
        name = f"{side}-{case}.png"
        report["screenshots"][name] = digest(
            page.screenshot(
                path=directory / name, full_page=True, animations="disabled"
            )
        )
    page.close()
    if not negative:
        raise ValueError(f"No negative dollar ticks observed on {side}")


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("local", type=Path)
    parser.add_argument("live", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.local.samefile(args.live):
        parser.error("Supply a separate snapshot of the live deployment")
    args.output.mkdir()
    report = {
        "public_url": PUBLIC_URL,
        "deployment_sha256": digest((args.live / "index.html").read_bytes()),
        "local": panel_hashes(args.local / "data"),
        "live": panel_hashes(args.live / "data"),
        "exports": {"local": {}, "live": {}},
        "screenshots": {},
        "discrepancies": {},
    }
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for side in ("local", "live"):
            capture(browser, getattr(args, side).resolve(), side, args.output, report)
        browser.close()
    (args.output / "qa.json").write_text(json.dumps(report, indent=2) + "\n")
    validate_evidence(args.output, args.local / "data")


if __name__ == "__main__":
    main()
