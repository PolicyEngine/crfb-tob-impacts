"""Run directly in the installed environment for the online smoke check."""

import json
import subprocess
import sys
import tomllib
from importlib import metadata
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CURRENT = (
    "https://github.com/PolicyEngine/policyengine-us/archive/"
    "180410fe35209fb8201378c1b32dadd38051c342.tar.gz"
)


def test_current_lock_uses_ci_archive():
    packages = tomllib.loads((ROOT / "uv.lock").read_text())["package"]
    (model,) = (p for p in packages if p["name"] == "policyengine-us")
    assert model["version"] == "1.729.0"
    assert model["source"] == {"url": CURRENT}
    assert model["sdist"]["hash"].startswith("sha256:")


def check_model(us: str, core: str, archive: str):
    assert metadata.version("policyengine-us") == us
    assert metadata.version("policyengine-core") == core
    direct = metadata.distribution("policyengine-us").read_text("direct_url.json")
    assert direct
    source = json.loads(direct)
    assert source["url"] == archive and "archive_info" in source


def check_current():
    for args in (["lock", "--dry-run", "--upgrade"], ["sync", "--frozen", "--dry-run"]):
        subprocess.run(["uv", *args, "--python", sys.executable], cwd=ROOT, check=True)
    assert metadata.version("policyengine") == "4.17.5"
    check_model("1.729.0", "3.27.1", CURRENT)


CERTIFIED = (
    "https://github.com/PolicyEngine/policyengine-us/archive/"
    "b587503d0505e8974a3b61f8052b0847ba5a3415.tar.gz"
)


def test_documented_installations():
    for path in ("REPRODUCIBILITY.md", "docs/current/budget-window-infill.md"):
        instructions = (ROOT / path).read_text()
        assert f"policyengine-us @ {CERTIFIED}" in instructions
        assert "--no-install-package policyengine-us" in instructions
        assert "3.26.1" in instructions
        assert CURRENT in instructions


def check_certified():
    check_model("1.700.2", "3.26.1", CERTIFIED)
    assert metadata.version("policyengine") == "4.5.1"
    direct = metadata.distribution("policyengine").read_text("direct_url.json")
    assert direct
    source = json.loads(direct)
    sibling = Path("../_worktrees/policyengine-py-crfb-longrun-full").resolve()
    assert source["url"] == sibling.as_uri()
    assert source["dir_info"]["editable"] is True
    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=sibling, text=True
    )
    assert revision.startswith("2750c83c")


if __name__ == "__main__":
    if sys.argv[1:] == ["certified"]:
        check_certified()
    elif not sys.argv[1:]:
        check_current()
    else:
        raise SystemExit("usage: test_locked_install.py [certified]")
