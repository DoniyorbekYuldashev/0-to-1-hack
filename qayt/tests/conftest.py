"""Tests run on their own simulator database in a temp folder (never var/qayt.duckdb)."""
import os
import shutil
import tempfile

import pytest

_TMP = tempfile.mkdtemp(prefix="qayt_test_")
os.environ["QAYT_VAR_DIR"] = _TMP
os.environ["QAYT_SOURCE"] = "simulator"
os.environ["QAYT_DRY_RUN"] = "1"
for _v in ("QAYT_DB", "TELEGRAM_BOT_TOKEN", "TELEGRAM_OWNER_CHAT_ID", "QAYT_SMS_URL", "QAYT_CALL_URL",
           "GUEST_TELEGRAM_BOT_TOKEN"):
    os.environ.pop(_v, None)

SEED = int(os.environ.get("QAYT_TEST_SEED", "11"))


@pytest.fixture(scope="session")
def sim():
    """12 months of simulator data + trained models, built once per test run."""
    from qayt.analytics import models
    from qayt.data.simulator import run

    counts = run(seed=SEED)
    models.train_all(force=True)
    yield counts
    from qayt import db

    db.close_all()


def pytest_sessionfinish(session, exitstatus):
    try:
        from qayt import db

        db.close_all()
    except Exception:
        pass
    shutil.rmtree(_TMP, ignore_errors=True)
