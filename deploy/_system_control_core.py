"""Access the shared ZNERTIA configuration primitives shipped with Setup."""

from __future__ import annotations

import sys
from pathlib import Path

_SYSTEM_CONTROL_BIN = (
    Path(__file__).resolve().parents[1] / "src" / "system-control" / "bin"
)
if str(_SYSTEM_CONTROL_BIN) not in sys.path:
    sys.path.insert(0, str(_SYSTEM_CONTROL_BIN))

from znertia_config_core import (  # noqa: F401,E402
    _absolute_lexical,
    Category,
    ConfigError,
    ConfigFile,
    ConfigIndex,
    ConfigPathError,
    MergeStrategy,
    check_override_root,
    check_override_tree,
    config_home_dir,
    load_index,
    override_exists,
    override_relative,
    read_override_file,
    safe_relative_path,
)
