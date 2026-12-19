"""Integration: the win-back funnel through the REAL SMS service (8701, contract v1.2).

Skipped unless the service answers. Run it first, e.g. `uv run refill up` in another terminal (or `uv run refill-sms serve`
in ../outreach_sms), then `uv run pytest tests/test_winback_services.py`. The call service is no longer used.
"""
import httpx
import pytest


def _up(port: int) -> bool:
    try:
        return httpx.get(f"http://127.0.0.1:{port}/health", timeout=1.5).status_code == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _up(8701), reason="SMS service not running")


def test_funnel_through_sms_service(sim):
    from refill.campaigns import store as cstore
    from refill.winback.channels import get_channels
    from refill.winback.funnel import FunnelParams, run

    chans = get_channels(use_services=True)
    assert getattr(chans["sms"], "kind", "") == "service" and set(chans) == {"sms"}
    s = run(FunnelParams(budget_uzs=1_000_000, seed=101), channels=chans, log=lambda *_: None)
    assert s["sms_statuses"].get("sent", 0) > 0
    assert s["results"]["local"]["treated"] > 0
    cstore.delete_run(s["run_id"])
