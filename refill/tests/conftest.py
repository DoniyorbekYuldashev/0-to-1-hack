"""Tests run on their own simulator database in a temp folder (never var/refill.duckdb)."""
import os
import shutil
import tempfile

import pytest

_TMP = tempfile.mkdtemp(prefix="refill_test_")
os.environ["REFILL_VAR_DIR"] = _TMP
os.environ["REFILL_SOURCE"] = "simulator"
os.environ["REFILL_DRY_RUN"] = "1"
for _v in ("REFILL_DB", "TELEGRAM_BOT_TOKEN", "TELEGRAM_OWNER_CHAT_ID", "REFILL_SMS_URL", "REFILL_CALL_URL",
           "GUEST_TELEGRAM_BOT_TOKEN"):
    os.environ.pop(_v, None)

SEED = int(os.environ.get("REFILL_TEST_SEED", "11"))


@pytest.fixture(scope="session")
def sim():
    """12 months of simulator data + trained models, built once per test run."""
    from refill.analytics import models
    from refill.data.simulator import run

    counts = run(seed=SEED)
    models.train_all(force=True)
    yield counts
    from refill import db

    db.close_all()


def pytest_sessionfinish(session, exitstatus):
    try:
        from refill import db

        db.close_all()
    except Exception:
        pass
    shutil.rmtree(_TMP, ignore_errors=True)
