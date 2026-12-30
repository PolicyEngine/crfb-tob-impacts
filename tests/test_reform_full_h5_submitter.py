from __future__ import annotations

from pathlib import Path
from datetime import datetime
from types import SimpleNamespace
import re

import pytest


def test_full_h5_modal_submitter_is_guarded_and_not_legacy_aggregate_path():
    source = Path("modal_batch/reform_full_h5.py").read_text(encoding="utf-8")

    required = [
        "submitter_consume_and_reserve(",
        "record_spawned_call(",
        "record_launched_call_ids(",
        "compute_reform_full_h5_cell_remote.spawn",
        "remote_bundle_sha",
        "compute_reform_full_h5_bundle_sha",
        "runtime_fingerprint",
        "policyengine_us_tree_sha256",
        "run_reform_full_h5_cell(",
        "require_object_store=True",
        "CANONICAL_LEDGER_PATH",
        "ledger_file.resolve() != CANONICAL_LEDGER_PATH.resolve()",
        'launch_mode not in {"sentinel", "full"}',
        "code_bundle_paths",
        "CODE_BUNDLE_PYTHON_DIRS",
        '"src"',
        '"modal_batch"',
        'rglob("*.py")',
        "expected_schema_manifest_payload",
        "expected_schema_manifest_text",
        "baseline_dataset_manifest_payload",
        "baseline_dataset_manifest_text",
        "load_expected_schema_manifest(expected_schema_manifest_path)",
        'status": "spawning"',
        "wait_for_completion",
        "call.get()",
        'status": "waiting_for_completion"',
        "compute_reform_full_h5_cell_remote.remote(payload)",
        "compute_reform_full_h5_cell_from_json",
        "_compute_reform_full_h5_payload",
        "remote-direct:",
        "DEFAULT_R2_MODAL_SECRET_NAME",
        "modal_batch/reform_full_h5.py",
        "uv.lock",
        'nonpreemptible=_env_bool("CRFB_REFORM_FULL_H5_MODAL_NONPREEMPTIBLE", True)',
    ]
    for text in required:
        assert text in source
    spawn_segment = source[
        source.index("call = compute_reform_full_h5_cell_remote.spawn") :
    ]
    assert spawn_segment.index("record_spawned_call(") < spawn_segment.index(
        "get_dashboard_url"
    )

    forbidden = [
        "load_baseline",
        "validate_baseline_reconciliation",
        "compute_scenario_household_metrics",
        "compute_reform_result",
        "compute_cell.spawn",
        "compute_year.spawn",
        "compute_scenario_artifact.spawn",
        "from .year_runner",
        "from year_runner",
    ]
    for text in forbidden:
        assert text not in source


def test_refuse_mixed_scoring_prefix_blocks_cross_scoring_overwrites(monkeypatch):
    import json

    from modal_batch import reform_full_h5 as submitter
    from src.reform_full_h5_contract import ReformCell

    class _Body:
        def __init__(self, payload: dict):
            self._payload = payload

        def read(self) -> bytes:
            return json.dumps(self._payload).encode()

    class _StubClient:
        def __init__(self, scoring: str | None):
            self._scoring = scoring

        def list_objects_v2(self, **_kwargs):
            if self._scoring is None:
                return {"Contents": []}
            return {
                "Contents": [
                    {
                        "Key": "crfb/reform_full_h5/p/reform_full_h5/year=2026/reform=option1/metadata.json"
                    },
                    {
                        "Key": "crfb/reform_full_h5/p/reform_full_h5/year=2026/reform=option1/scenario.h5"
                    },
                ]
            }

        def get_object(self, **_kwargs):
            return {"Body": _Body({"scoring_type": self._scoring})}

    static_cells = [ReformCell(year=2026, reform="option1", scoring_type="static")]
    behavioral_cells = [
        ReformCell(year=2026, reform="option1", scoring_type="behavioral")
    ]

    # Mixed scoring within one request is refused outright.
    monkeypatch.setattr(submitter, "_boto3_client_from_env", lambda: _StubClient(None))
    try:
        submitter._refuse_mixed_scoring_prefix("p", static_cells + behavioral_cells)
    except submitter.ApprovalGuardError:
        pass
    else:
        raise AssertionError("Mixed-scoring request should be refused")

    # A prefix already holding static artifacts refuses behavioral cells.
    monkeypatch.setattr(
        submitter, "_boto3_client_from_env", lambda: _StubClient("static")
    )
    try:
        submitter._refuse_mixed_scoring_prefix("p", behavioral_cells)
    except submitter.ApprovalGuardError:
        pass
    else:
        raise AssertionError("Cross-scoring prefix reuse should be refused")

    # Same scoring type and empty prefixes pass.
    submitter._refuse_mixed_scoring_prefix("p", static_cells)
    monkeypatch.setattr(submitter, "_boto3_client_from_env", lambda: _StubClient(None))
    submitter._refuse_mixed_scoring_prefix("p", behavioral_cells)


@pytest.mark.parametrize("kind", ["balanced_fix", "full_h5"])
def test_frozen_submission_prefix(monkeypatch, kind):
    from modal_batch import balanced_fix, reform_full_h5
    from src.reform_full_h5_worker import object_store_keys

    class Frozen(datetime):
        @classmethod
        def now(cls):
            return cls(2026, 12, 27, 12)

    if kind == "balanced_fix":
        module = balanced_fix
        submit = module.submit_balanced_fix
        options = {"use_live_static_provenance": False}
        keys = module._object_store_keys
    else:
        module = reform_full_h5
        submit = module.submit_reform_full_h5
        options = {"reforms": "option12"}
        keys = object_store_keys
        monkeypatch.setattr(
            module, "compute_reform_full_h5_bundle_sha", lambda **kw: "x"
        )

    manifests = []
    monkeypatch.setattr(module, "datetime", Frozen)
    monkeypatch.setattr(module, "_MODAL_IMPORT_FAILED", False)
    monkeypatch.setattr(
        module, "_write_json", lambda path, data: manifests.append((path, data))
    )
    for override in ({}, {}, {"run_prefix": "historical"}):
        submit(years="2035", dry_run=True, **options, **override)
    assert len({path for path, _ in manifests}) == 3
    assert manifests[-1][1]["run_prefix"] == "historical"
    trees = set()
    for path, data in manifests:
        prefix = data["run_prefix"]
        if prefix != "historical":
            assert re.fullmatch(rf"{kind}_20261227_120000_[0-9a-f]{{32}}", prefix)
        assert prefix in path.name
        if kind == "full_h5":
            assert f"run_prefix={prefix} " in data["canonical_submit_command"]
        objects = keys(
            config=SimpleNamespace(prefix="test"),
            run_prefix=prefix,
            year=2035,
            reform_id="option12",
        )
        assert all(f"/{prefix}/" in key for key in objects)
        trees.add(objects[0])
    assert len(trees) == 3
