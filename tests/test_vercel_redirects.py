import json
import re
from pathlib import Path

import pytest

DIRECT_HOST = "crfb-tob-impacts.vercel.app"
PUBLIC_ORIGIN = "https://www.policyengine.org"
DASHBOARD_PATH = "/us/taxation-of-benefits-reforms"
CONFIG_PATH = Path(__file__).resolve().parents[1] / "vercel.json"


def redirect_for(path, forwarded_host):
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    headers = {"x-forwarded-host": forwarded_host}
    for redirect in config.get("redirects", []):
        match = re.fullmatch(redirect["source"], path)
        if match and all(
            condition["type"] == "header"
            and re.fullmatch(condition["value"], headers.get(condition["key"], ""))
            for condition in redirect.get("has", [])
        ):
            destination = redirect["destination"]
            for index, group in enumerate(match.groups(), start=1):
                destination = destination.replace(f"${index}", group)
            return (308 if redirect["permanent"] else 307), destination
    return None


@pytest.mark.parametrize("path", ["/", f"{DASHBOARD_PATH}/paper/"])
def test_direct_visits_redirect_to_policyengine(path):
    public_path = DASHBOARD_PATH if path == "/" else path
    assert redirect_for(path, DIRECT_HOST) == (308, PUBLIC_ORIGIN + public_path)


@pytest.mark.parametrize("path", ["/", f"{DASHBOARD_PATH}/paper/"])
@pytest.mark.parametrize(
    "host",
    [
        "www.policyengine.org",
        "crfb-tob-impacts-git-example-policyengine.vercel.app",
        "crfb-tob-impactsXvercelXapp",
    ],
)
def test_other_hosts_do_not_redirect(path, host):
    assert redirect_for(path, host) is None
