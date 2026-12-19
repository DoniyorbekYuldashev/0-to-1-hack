"""Integration: the funnel through the REAL SMS (8701) and call (8702) services (contract v1.2).

Skipped unless both services answer. Run them first, e.g. `uv run qayt up` in another terminal (or
`uv run qayt-sms serve` and `uv run qayt-call serve` in the sibling folders), then `uv run pytest tests/test_winback_services.py`.
"""
import os
import tempfile

import httpx
import pytest

os.environ.setdefault("QAYT_WINBACK_DB", os.path.join(tempfile.mkdtemp(prefix="qayt_wbs_"), "winback.sqlite3"))


def _up(port: int) -> bool:
    try:
        return httpx.get(f"http://127.0.0.1:{port}/health", timeout=1.5).status_code == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not (_up(8701) and _up(8702)), reason="SMS/call services not running")


def test_funnel_through_services_recovers_reasons(sim):
    from qayt.winback.channels import get_channels
    from qayt.winback.funnel import FunnelParams, run

    chans = get_channels(use_services=True)
    assert getattr(chans["sms"], "kind", "") == "service" and getattr(chans["call"], "kind", "") == "service"
    s = run(FunnelParams(budget_uzs=1_000_000, seed=101), channels=chans, log=lambda *_: None)
    assert s["wave1"]["sms_statuses"].get("sent", 0) > 0
    assert s["wave2"]["called"] > 0 and s["wave2"]["interviewed"] > 0
    assert s["proof"]["mix_overlap"] >= 0.7
    from qayt.winback import store

    sources = {i["source"] for i in store.insights(s["run_id"], include_live=False)}
    assert sources <= {"keywords", "claude"}
