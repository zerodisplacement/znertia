"""ZNERTIA fresh-system installer.

Stages A-F provide read-only preflight, Debian package preparation, verified
user-local runtimes, manifest deployment, first-login preparation, and final
validation. System mutations use narrow sudo operations; desktop configuration
is owned by the target user.
"""

from __future__ import annotations

__version__ = "1.0.0"
SCHEMA_VERSION = 1
