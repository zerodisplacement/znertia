"""Machine-local deployment overrides.

Machine facts never live in Git. A local profile may pin values that detection
cannot resolve reliably, for example a backlight device name. The file is
optional and intentionally tiny:

```toml
schema_version = 1

[tokens]
BACKLIGHT_DEVICE = "intel_backlight"
KEYBOARD_LAYOUT = "us"
LOCALE = "en_IN.UTF-8"
```

Only known deployment tokens may be overridden. ``HOME`` and the XDG roots are
never accepted from the local file because they describe the process
environment, not the machine profile.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Mapping

from .render import KNOWN_TOKENS

LOCAL_SCHEMA_VERSION = 1
PROTECTED_TOKENS = frozenset(
    {
        "HOME",
        "CONFIG_HOME",
        "DATA_HOME",
        "STATE_HOME",
        "CACHE_HOME",
        "RUNTIME_DIR",
        "USER",
    }
)


class LocalProfileError(ValueError):
    """The optional local profile is malformed or tries to override a protected token."""


def load_local_tokens(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except OSError as exc:
        raise LocalProfileError(f"cannot read local profile {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise LocalProfileError(f"invalid local profile {path}: {exc}") from exc

    schema_version = data.get("schema_version")
    if schema_version != LOCAL_SCHEMA_VERSION:
        raise LocalProfileError(
            f"unsupported local profile schema_version in {path}: {schema_version!r}"
        )

    tokens = data.get("tokens", {})
    if not isinstance(tokens, dict):
        raise LocalProfileError(f"local profile {path}: [tokens] must be a table")

    resolved: dict[str, str] = {}
    for key, value in tokens.items():
        if not isinstance(key, str) or key not in KNOWN_TOKENS:
            raise LocalProfileError(
                f"local profile {path}: unknown token override {key!r}"
            )
        if key in PROTECTED_TOKENS:
            raise LocalProfileError(
                f"local profile {path}: token {key} is environment-derived "
                "and cannot be overridden"
            )
        if not isinstance(value, str) or not value:
            raise LocalProfileError(
                f"local profile {path}: token {key} must be a non-empty string"
            )
        resolved[key] = value
    return resolved


def merge_tokens(
    base: Mapping[str, str], overrides: Mapping[str, str]
) -> dict[str, str]:
    merged = dict(base)
    for key, value in overrides.items():
        if key not in merged:
            raise LocalProfileError(f"unknown token override {key!r}")
        merged[key] = value
    return merged
