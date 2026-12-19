"""Real APT dependency-resolution regression tests.

The original ZNERTIA installation failure was not a mock: Debian trixie's
``libxkbcommon0`` (1.7.0-2) satisfies neither Hyprland's
``libxkbcommon0 (>= 1.12.3)`` dependency nor APT's default candidate policy,
because ``trixie-backports`` is published with ``NotAutomatic: yes`` and gets
priority 100. A simulation against the real APT solver therefore rejected the
plan even though the backports archive contained a suitable 1.13.1 build.

These tests build a throwaway APT root with two local ``file://`` archives
that mirror those properties, then run the *same* argument vectors the
installer builds. They assert that the plan fails without a target release and
succeeds when the declared backports suite is targeted, so the regression is
reproduced against the actual resolver rather than a canned success result.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from installer.lib.apt import apt_install_argv

APT_GET = shutil.which("apt-get")
APT_CACHE = shutil.which("apt-cache")
DPKG = shutil.which("dpkg")


def _is_debian_trixie() -> bool:
    """True only on the Debian 13 target this regression reproduces on.

    Ubuntu's APT solver phrases the same unmet-dependency failure without
    the stable candidate the assertions look for, so this test cannot
    reproduce the original failure there; it still runs on Debian trixie.
    """

    try:
        fields = {}
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            fields[key.strip()] = value.strip().strip('"')
    except OSError:
        return False
    return fields.get("ID") == "debian" and fields.get("VERSION_ID") == "13"

STABLE_VERSION = "1.7.0-2"
BACKPORTS_VERSION = "1.13.1-1~bpo13+1"
HYPRLAND_VERSION = "0.55.2+ds-1~bpo13+1"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _architecture() -> str:
    if DPKG:
        try:
            result = subprocess.run(
                [DPKG, "--print-architecture"],
                capture_output=True,
                text=True,
                check=False,
            )
        except OSError:
            result = None
        if result is not None and result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    return "amd64"


@unittest.skipUnless(
    APT_GET and APT_CACHE and DPKG and _is_debian_trixie(),
    "real resolver tests require apt-get/apt-cache/dpkg on Debian 13 (trixie)",
)
class AptDependencyResolutionTests(unittest.TestCase):
    """Exercise the real APT solver in an isolated, network-free root."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._temp = tempfile.TemporaryDirectory(prefix="znertia-apt-")
        cls.root = Path(cls._temp.name)
        cls.arch = _architecture()
        cls.repo = cls.root / "repo"
        cls.apt = cls.root / "apt"
        cls._build_archive()
        cls._build_apt_root()
        update = cls._run_apt(["update"])
        if update.returncode != 0:
            cls._temp.cleanup()
            raise unittest.SkipTest(
                "isolated apt-get update failed: "
                + (update.stderr.strip() or update.stdout.strip())
            )

    @classmethod
    def tearDownClass(cls) -> None:
        cls._temp.cleanup()

    # -- archive/root construction ----------------------------------------

    @classmethod
    def _build_archive(cls) -> None:
        arch = cls.arch
        _write(
            cls.repo / "stable/dists/stable/Release",
            (
                "Origin: ZNERTIA Test\n"
                "Label: ZNERTIA Test\n"
                "Suite: stable\n"
                "Codename: stable\n"
                f"Architectures: {arch}\n"
                "Components: main\n"
                "Description: stable test archive\n"
            ),
        )
        _write(
            cls.repo / f"stable/dists/stable/main/binary-{arch}/Packages",
            (
                "Package: libxkbcommon0\n"
                f"Version: {STABLE_VERSION}\n"
                f"Architecture: {arch}\n"
                "Maintainer: ZNERTIA Test <test@example.com>\n"
                "Description: stable libxkbcommon0\n"
                f"Filename: pool/main/libx/libxkbcommon0_{STABLE_VERSION}_{arch}.deb\n"
                "Size: 1\n"
                "\n"
            ),
        )
        _write(
            cls.repo / "backports/dists/stable-backports/Release",
            (
                "Origin: ZNERTIA Test\n"
                "Label: ZNERTIA Test\n"
                "Suite: stable-backports\n"
                "Codename: stable-backports\n"
                "NotAutomatic: yes\n"
                "ButAutomaticUpgrades: yes\n"
                f"Architectures: {arch}\n"
                "Components: main\n"
                "Description: backports test archive\n"
            ),
        )
        _write(
            cls.repo
            / f"backports/dists/stable-backports/main/binary-{arch}/Packages",
            (
                "Package: hyprland\n"
                f"Version: {HYPRLAND_VERSION}\n"
                f"Architecture: {arch}\n"
                "Maintainer: ZNERTIA Test <test@example.com>\n"
                "Depends: libxkbcommon0 (>= 1.12.3)\n"
                "Description: test Hyprland package\n"
                f"Filename: pool/main/h/hyprland/hyprland_{HYPRLAND_VERSION}_{arch}.deb\n"
                "Size: 1\n"
                "\n"
                "Package: libxkbcommon0\n"
                f"Version: {BACKPORTS_VERSION}\n"
                f"Architecture: {arch}\n"
                "Maintainer: ZNERTIA Test <test@example.com>\n"
                "Description: backports libxkbcommon0\n"
                f"Filename: pool/main/libx/libxkbcommon0_{BACKPORTS_VERSION}_{arch}.deb\n"
                "Size: 1\n"
                "\n"
            ),
        )

    @classmethod
    def _build_apt_root(cls) -> None:
        for relative in (
            "etc/apt/sources.list.d",
            "etc/apt/preferences.d",
            "etc/apt/apt.conf.d",
            "var/lib/apt/lists/partial",
            "var/lib/dpkg/info",
            "var/lib/dpkg/updates",
            "var/cache/apt/archives/partial",
            "var/log/apt",
        ):
            (cls.apt / relative).mkdir(parents=True, exist_ok=True)
        # An empty status database means every fixture package must be
        # installed by the plan; nothing is pre-satisfied.
        _write(cls.apt / "var/lib/dpkg/status", "")
        _write(cls.apt / "empty.conf", "")
        _write(
            cls.apt / "etc/apt/sources.list",
            (
                f"deb [trusted=yes] file://{cls.repo}/stable stable main\n"
                f"deb [trusted=yes] file://{cls.repo}/backports "
                "stable-backports main\n"
            ),
        )

    # -- execution --------------------------------------------------------

    @classmethod
    def _options(cls) -> list[str]:
        apt = cls.apt
        return [
            "-o", f"Dir::Etc::sourcelist={apt}/etc/apt/sources.list",
            "-o", f"Dir::Etc::sourceparts={apt}/etc/apt/sources.list.d",
            "-o", f"Dir::Etc::preferences={apt}/etc/apt/preferences",
            "-o", f"Dir::Etc::preferencesparts={apt}/etc/apt/preferences.d",
            "-o", f"Dir::Etc::parts={apt}/etc/apt/apt.conf.d",
            "-o", f"Dir::State::lists={apt}/var/lib/apt/lists",
            "-o", f"Dir::State::status={apt}/var/lib/dpkg/status",
            "-o", f"Dir::Cache={apt}/var/cache/apt",
            "-o", f"Dir::Log={apt}/var/log/apt",
            "-o", f"APT::Architecture={cls.arch}",
            "-o", f"APT::Architectures::={cls.arch}",
            "-o", "Acquire::Languages=none",
            "-o", "Acquire::AllowInsecureRepositories=true",
            "-o", "Acquire::AllowDowngradeToInsecureRepositories=true",
            "-o", "Debug::NoLocking=1",
        ]

    @classmethod
    def _environment(cls) -> dict[str, str]:
        # APT_CONFIG=<empty file> keeps host apt.conf from leaking in.
        return dict(
            os.environ,
            LC_ALL="C",
            LANG="C",
            APT_CONFIG=str(cls.apt / "empty.conf"),
        )

    @classmethod
    def _run_apt(cls, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["apt-get", *cls._options(), *args],
            capture_output=True,
            text=True,
            env=cls._environment(),
            check=False,
        )

    def _run_plan(self, plan: list[str]) -> subprocess.CompletedProcess[str]:
        # Preserve the plan's own options/flags and insert only the sandbox
        # isolation options after the executable, so -t/-s/package arguments
        # are exactly what the installer would use.
        return self._run_apt(list(plan[1:]))

    # -- tests ------------------------------------------------------------

    def test_default_release_reproduces_original_dependency_failure(self) -> None:
        plan = apt_install_argv(["hyprland"], simulate=True)
        completed = self._run_plan(plan)
        combined = completed.stdout + completed.stderr

        self.assertNotEqual(
            completed.returncode,
            0,
            "the untargeted plan must still reproduce the original failure",
        )
        self.assertIn("libxkbcommon0", combined)
        self.assertIn("1.12.3", combined)
        self.assertIn(STABLE_VERSION, combined)
        self.assertIn("unmet dependencies", combined)

    def test_backports_target_selects_newer_library(self) -> None:
        plan = apt_install_argv(
            ["hyprland"],
            simulate=True,
            target_release="stable-backports",
        )
        completed = self._run_plan(plan)
        combined = completed.stdout + completed.stderr

        self.assertEqual(
            completed.returncode,
            0,
            "targeting the backports suite must resolve Hyprland:\n" + combined,
        )
        self.assertIn(BACKPORTS_VERSION, combined)
        self.assertNotIn(f"libxkbcommon0 ({STABLE_VERSION}", combined)

    def test_default_candidate_prefers_stable_despite_newer_backports(self) -> None:
        completed = subprocess.run(
            [
                "apt-cache",
                *self._options(),
                "policy",
                "libxkbcommon0",
            ],
            capture_output=True,
            text=True,
            env=self._environment(),
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn(f"Candidate: {STABLE_VERSION}", completed.stdout)
        self.assertIn(BACKPORTS_VERSION, completed.stdout)
        self.assertIn("stable-backports", completed.stdout)

    def test_simulation_and_install_plans_are_identical_apart_from_dash_s(
        self,
    ) -> None:
        simulation = apt_install_argv(
            ["hyprland"],
            simulate=True,
            target_release="stable-backports",
        )
        install = apt_install_argv(
            ["hyprland"],
            target_release="stable-backports",
        )
        self.assertIn("-s", simulation)
        self.assertNotIn("-s", install)
        self.assertEqual(
            [item for item in simulation if item != "-s"],
            install,
        )


if __name__ == "__main__":
    unittest.main()
