import os
import unittest

tmp = os.environ.get("SLOTLOCK_TEST_DIR")
if (
    not tmp
    or not tmp.startswith("/tmp/slotlock-test.")
    or os.environ.get("DATABASE_URI")
    != f"postgresql+psycopg://slotlock@/postgres?host={tmp}"
    or os.environ.get("REDIS_URL") != f"unix://{tmp}/redis.sock"
):
    raise unittest.SkipTest(
        "Use uv run --locked bash tests/run.sh with isolated services"
    )
