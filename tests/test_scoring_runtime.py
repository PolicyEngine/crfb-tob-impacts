import ast
import hashlib
import json
from unittest.mock import Mock

import pytest

from scripts import aggregate_reform_full_h5_results as aggregate
from src import runtime_config as runtime


@pytest.fixture
def baseline(tmp_path, monkeypatch):
    dataset = tmp_path / "2035.h5"
    dataset.write_bytes(b"synthetic")
    dataset.with_suffix(".h5.metadata.json").write_text(
        json.dumps({"year": 2035, "policyengine_us": {"version": "1.700.2"}})
    )
    loader = Mock()
    monkeypatch.setattr(aggregate, "load_baseline", loader)
    return dict(
        year=2035, baselines={}, baseline_dir=tmp_path, compute_missing_baselines=True
    )


def test_development_runtime_rejected_before_load(baseline, monkeypatch):
    monkeypatch.setattr(runtime.package_metadata, "version", lambda name: "1.729.0")
    with pytest.raises(ValueError, match="policyengine-us.*1.729.0.*1.700.2"):
        aggregate._load_or_compute_baseline(**baseline)
    aggregate.load_baseline.assert_not_called()


def test_read_only(baseline):
    baseline["compute_missing_baselines"] = False
    assert aggregate._load_or_compute_baseline(**baseline) is None
    baseline["baselines"][2035] = cached = object()
    assert aggregate._load_or_compute_baseline(**baseline) is cached
    aggregate.load_baseline.assert_not_called()


@pytest.fixture
def published(baseline, tmp_path, monkeypatch):
    pins = (runtime.SCORING_DOCS / "scoring-requirements.txt").read_text()
    versions = dict(line.split("==") for line in pins.splitlines())
    monkeypatch.setattr(runtime.package_metadata, "version", versions.__getitem__)
    monkeypatch.setattr(runtime, "SCORING_DOCS", tmp_path)
    (tmp_path / "scoring-requirements.txt").write_text(pins)
    digest = hashlib.sha256(b"synthetic").hexdigest()
    record = {"baselines": [{"year": 2035, "h5_sha256": digest}]}
    (tmp_path / "run-provenance.json").write_text(json.dumps(record))
    return versions


def test_matching_runtime_records_baseline(baseline, published):
    records = {}
    result = aggregate._load_or_compute_baseline(**baseline, scoring_runtimes=records)
    assert result is aggregate.load_baseline.return_value
    assert records[2035]["packages"]["policyengine-us"] == "1.700.2"
    assert (
        records[2035]["baseline_h5_sha256"] == hashlib.sha256(b"synthetic").hexdigest()
    )
    assert records[2035]["behavioral_patch_sha256"] is None


def test_core_mismatch(baseline, published):
    published["policyengine-core"] = "3.27.1"
    with pytest.raises(ValueError, match="policyengine-core"):
        aggregate._load_or_compute_baseline(**baseline)
    aggregate.load_baseline.assert_not_called()


def test_wrong_snapshot(baseline, published, tmp_path):
    (tmp_path / "2035.h5").write_bytes(b"other")
    with pytest.raises(ValueError, match="SHA256"):
        aggregate._load_or_compute_baseline(**baseline)
    aggregate.load_baseline.assert_not_called()


def test_wrong_sidecar(baseline, published, tmp_path):
    (tmp_path / "2035.h5.metadata.json").write_text(
        json.dumps({"year": 2035, "policyengine_us": {"version": "1.729.0"}})
    )
    with pytest.raises(ValueError, match="H5 metadata"):
        aggregate._load_or_compute_baseline(**baseline)
    aggregate.load_baseline.assert_not_called()


def test_behavioral_requires_backport(baseline, published, monkeypatch):
    monkeypatch.setattr("inspect.getsource", lambda method: "unpatched")
    with pytest.raises(ValueError, match="Core #521"):
        aggregate._load_or_compute_baseline(**baseline, behavioral=True)
    aggregate.load_baseline.assert_not_called()


@pytest.mark.parametrize("runner", ["reform_full_h5", "balanced_fix"])
def test_modal_defaults_match_published_stack(runner):
    pins = (runtime.SCORING_DOCS / "scoring-requirements.txt").read_text().splitlines()
    record = json.loads((runtime.SCORING_DOCS / "run-provenance.json").read_text())
    for run in record["runs"]:
        for name, version in run["packages"].items():
            assert f"{name}=={version}" in pins

    # Inspect defaults without importing Modal or consulting local overrides.
    source = runtime.REPO_ROOT / "modal_batch" / f"{runner}.py"
    env = next(
        node.value
        for node in ast.parse(source.read_text()).body
        if isinstance(node, ast.Assign)
        and ast.unparse(node.targets[0]) == "RESOLVED_RUNTIME_ENV"
    )
    defaults = {
        key.value: value.args[1].value for key, value in zip(env.keys, env.values)
    }
    wrapper = defaults.pop("CRFB_POLICYENGINE_VERSION")
    assert {f"policyengine=={wrapper}", *defaults.values()} == set(pins)


def test_mixed_year_checks_patch_before_static_load(tmp_path, published, monkeypatch):
    status = tmp_path / "status.csv"
    status.write_text(
        "year,reform_name,scoring_type,reform_h5_status,scenario_h5_uri\n"
        "2035,option1,static,complete,r2://test/a\n"
        "2035,option2,behavioral,complete,r2://test/b\n"
    )
    monkeypatch.setattr(aggregate, "_r2_client_from_env", Mock())
    monkeypatch.setattr(aggregate, "_download_r2_object", Mock())
    monkeypatch.setattr(aggregate, "_aggregate_full_output_h5", Mock())
    monkeypatch.setattr(
        aggregate,
        "build_reform_result_from_aggregates",
        lambda **kwargs: {"year": kwargs["year"], "reform_name": kwargs["reform_id"]},
    )
    source = "\n".join(
        line[1:]
        for line in runtime.CORE_PATCH.read_text().splitlines()
        if line[:2] == "+ "
    )
    monkeypatch.setattr("inspect.getsource", lambda method: source)
    summary_path = tmp_path / "summary.json"
    aggregate.aggregate_live_full_h5_results(
        live_status_path=status,
        existing_results_path=tmp_path / "missing.csv",
        baseline_dir=tmp_path,
        cache_dir=tmp_path,
        output_path=tmp_path / "output.csv",
        summary_path=summary_path,
        compute_missing_baselines=True,
        limit=None,
    )
    aggregate.load_baseline.assert_called_once()
    records = json.loads(summary_path.read_text())["recomputed_baselines"]
    assert (
        records["2035"]["behavioral_patch_sha256"]
        == hashlib.sha256(runtime.CORE_PATCH.read_bytes()).hexdigest()
    )
