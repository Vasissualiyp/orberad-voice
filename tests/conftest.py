"""Every test of the plugin is isolated by core's plugin: own ORBERAD_HOME, HOME and XDG roots, no
ORBERAD_* or tmux from outside, no connection that leaves this machine."""

from __future__ import annotations

import os
from pathlib import Path

# the isolation gives each test a HOME of its own; the browsers live under the real one
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache" / "ms-playwright"))

pytest_plugins = ["orberad.testing.isolation"]
