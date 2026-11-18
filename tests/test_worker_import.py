import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_worker_module_imports_without_app_settings(tmp_path):
    """CI and fresh machines have no .env; importing the worker must not need UYREN_ENV and secrets."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("UYREN_")}
    env["PYTHONPATH"] = str(ROOT)

    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", "import app.worker as w; print(w.WorkerSettings.redis_settings.port)"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr[-500:]
    assert result.stdout.strip() == "6381"


def test_worker_redis_address_follows_the_environment(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("UYREN_")}
    env.update(PYTHONPATH=str(ROOT), UYREN_REDIS_URL="redis://example.internal:7000/2")

    result = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-c",
            "import app.worker as w; s = w.WorkerSettings.redis_settings; print(s.host, s.port, s.database)",
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.stdout.strip() == "example.internal 7000 2", result.stderr[-500:]
