import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture
def state(tmp_path, monkeypatch):
    d = tmp_path / "state"
    d.mkdir()
    monkeypatch.setenv("MODEL_ROUTER_STATE", str(d))
    return d


@pytest.fixture
def hook(state):
    """Run a hook script the way Claude Code does: JSON on stdin, JSON on stdout."""
    def run(name, payload, raw=None):
        p = subprocess.run([sys.executable, str(ROOT / "hooks" / name)],
                           input=raw if raw is not None else json.dumps(payload),
                           capture_output=True, text=True, env={**os.environ, "MODEL_ROUTER_STATE": str(state)})
        assert p.returncode == 0, p.stderr
        return json.loads(p.stdout) if p.stdout.strip() else None
    return run
