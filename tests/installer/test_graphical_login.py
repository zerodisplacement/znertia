from __future__ import annotations

import io
import os
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from installer.lib.graphical_login import (
    PACKAGES,
    GreeterPaths,
    apply_graphical_login,
)
from installer.lib.log import Logger

from .fakes import FakeRunner, privileges, result

REPO_ROOT = Path(__file__).resolve().parents[2]


def quiet() -> Logger:
    return Logger(quiet=True, stdout=io.StringIO(), stderr=io.StringIO())


class Workspace:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.home = root / "home"
        self.home.mkdir(parents=True)
        theme = self.home / ".local/share/znertia/theme-system"
        user_theme = self.home / ".config/theme-system"
        state = self.home / ".local/state/znertia/theme/state"
        state.mkdir(parents=True)
        (user_theme / "fonts").mkdir(parents=True)
        (user_theme / "themes/everforest").mkdir(parents=True)
        (theme / "generated/greetd").mkdir(parents=True)
        (theme / "generated/wallpaper").mkdir(parents=True)
        (theme / "themes/everforest").mkdir(parents=True)
        (theme / "themes/everforest/wallpapers").mkdir(parents=True)
        (user_theme / "fonts/fonts.toml").write_text(
            "[meta]\ndefault = \"caskaydia-cove\"\n\n"
            "[fonts.caskaydia-cove]\n"
            "label = \"CaskaydiaCove Nerd Font\"\n"
            "family = \"CaskaydiaCove Nerd Font\"\n"
            "mono = \"CaskaydiaCove Nerd Font Mono\"\n"
            "css = \"monospace\"\n"
            "mono_css = \"monospace\"\n"
            "size = 11\n\n"
            "[fonts.jetbrains-mono]\n"
            "label = \"JetBrainsMono Nerd Font\"\n"
            "family = \"JetBrainsMono Nerd Font\"\n"
            "mono = \"JetBrainsMono Nerd Font Mono\"\n"
            "css = \"'JetBrainsMono Nerd Font', monospace\"\n"
            "mono_css = \"'JetBrainsMono Nerd Font Mono', monospace\"\n"
            "size = 11\n",
            encoding="utf-8",
        )
        (user_theme / "themes/everforest/colors.toml").write_text(
            "[metadata]\n"
            "id = \"everforest\"\n"
            "name = \"Everforest\"\n"
            "variant = \"dark\"\n"
            "contrast = \"medium\"\n"
            "source = \"test\"\n"
            "wallpaper = \"wallpapers/test.png\"\n"
            "notes = \"test\"\n\n"
            "[palette.background]\n"
            "primary = \"#2D353B\"\nsecondary = \"#343F44\"\ntertiary = \"#3D484D\"\n\n"
            "[palette.foreground]\n"
            "primary = \"#D3C6AA\"\nsecondary = \"#9DA9A0\"\nmuted = \"#9DA9A0\"\n\n"
            "[palette.accent]\n"
            "primary = \"#7FBBB3\"\nsecondary = \"#83C092\"\n\n"
            "[palette.status]\n"
            "success = \"#A7C080\"\nwarning = \"#DBBC7F\"\nerror = \"#E67E80\"\ninfo = \"#7FBBB3\"\n\n"
            "[palette.border]\n"
            "active = \"#7FBBB3\"\ninactive = \"#475258\"\n\n"
            "[palette.selection]\n"
            "background = \"#3D484D\"\nforeground = \"#D3C6AA\"\n\n"
            "[palette.surface]\n"
            "primary = \"#343F44\"\nsecondary = \"#3D484D\"\nelevated = \"#4F585E\"\n",
            encoding="utf-8",
        )
        (state / "current-theme").write_text("everforest\n", encoding="utf-8")
        (state / "font").write_text("caskaydia-cove\n", encoding="utf-8")
        (theme / "generated/greetd/gtkgreet.css").write_text(
            "/* generated */\n#input-field { color: #D3C6AA; }\n", encoding="utf-8"
        )
        (theme / "generated/wallpaper/current").write_bytes(b"\x89PNG\r\n\x1a\nwallpaper")
        (theme / "themes/everforest/wallpapers/test.png").write_bytes(b"theme-wallpaper")
        fonts = self.home / ".local/share/fonts/CaskaydiaCove"
        fonts.mkdir(parents=True)
        (fonts / "CaskaydiaCoveNerdFontMono-Regular.ttf").write_bytes(b"font")
        (fonts / "CaskaydiaCoveNerdFont-Regular.ttf").write_bytes(b"other-font")

        self.paths = GreeterPaths(
            config=root / "etc/greetd/config.toml",
            environments=root / "etc/greetd/environments",
            css=root / "etc/greetd/znertia-greeter.css",
            background=root / "etc/greetd/znertia-greeter-wallpaper",
            wordmark=root / "etc/greetd/znertia-greeter-wordmark.png",
            arrow=root / "etc/greetd/znertia-greeter-arrow.svg",
            session=root / "usr/share/wayland-sessions/znertia.desktop",
            seatd_dropin=root / "etc/systemd/system/greetd.service.d/10-znertia-seatd.conf",
            session_wrapper=root / "usr/local/bin/znertia-session",
        )


def handler_factory(state: dict[str, bool] | None = None):
    installed = {name: True for name in PACKAGES}
    if state is not None:
        installed.update(state)

    def handler(argv):
        if argv[0] == "dpkg-query":
            package = argv[-1]
            if not installed.get(package, True):
                return result(argv, returncode=1)
            return result(argv, stdout="install ok installed\n")
        if argv[:2] == ("sudo", "apt-get") and "install" in argv:
            for package in installed:
                installed[package] = True
        if argv[:2] == ("sudo", "install"):
            destination = Path(argv[-1])
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(argv[-2], destination)
        if argv[:3] == ("sudo", "mkdir", "-p"):
            Path(argv[-1]).mkdir(parents=True, exist_ok=True)
        if argv[:3] == ("sudo", "rm", "-f"):
            Path(argv[-1]).unlink(missing_ok=True)
        return result(argv)

    return handler


def run_login(
    workspace: Workspace,
    runner: FakeRunner,
    *,
    greeter_user: str | None = "_greetd",
    dry_run: bool = False,
    repo_root: Path | None = REPO_ROOT,
):
    return apply_graphical_login(
        runner=runner,
        privileges=privileges(home=str(workspace.home)),
        logger=quiet(),
        dry_run=dry_run,
        home=workspace.home,
        repo_root=repo_root,
        paths=workspace.paths,
        greeter_user=greeter_user,
        policy_rc=workspace.root / "usr/sbin/policy-rc.d",
        patched_gtkgreet=workspace.root / "usr/local/bin/gtkgreet-znertia",
    )


class GraphicalLoginTests(unittest.TestCase):
    def test_installs_gtkgreet_under_cage_and_enables_units(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner)
            self.assertTrue(report.applied, report.warnings)
            self.assertTrue(report.service_enabled)
            self.assertTrue(report.seatd_enabled)
            self.assertTrue(report.default_target)
            text = workspace.paths.config.read_text(encoding="utf-8")
            self.assertIn("[default_session]", text)
            self.assertIn('user = "_greetd"', text)
            self.assertIn("vt = 1", text)
            self.assertIn("/usr/bin/cage -d -s -- /usr/bin/gtkgreet", text)
            self.assertIn(f"--command {workspace.paths.session_wrapper}", text)
            self.assertIn(f"--style {workspace.paths.css}", text)
            self.assertNotIn("tuigreet", text)
            self.assertNotIn("agreety", text)
            self.assertNotIn("[initial_session]", text)
            self.assertNotIn("autologin =", text)

            document = tomllib.loads(text)
            self.assertEqual(document["terminal"]["vt"], 1)
            self.assertEqual(document["default_session"]["user"], "_greetd")
            self.assertIn(
                "gtkgreet", document["default_session"]["command"]
            )
            self.assertIn(
                f"--command {workspace.paths.session_wrapper}",
                document["default_session"]["command"],
            )

            joined = " ".join(" ".join(command) for command in runner.commands)
            self.assertIn("sudo usermod -aG", joined)
            self.assertIn("_greetd", joined)
            self.assertIn("sudo systemctl enable seatd.service", joined)
            self.assertIn("sudo systemctl enable greetd.service", joined)
            self.assertIn("sudo systemctl set-default graphical.target", joined)
            self.assertFalse(any(c[0] == "sudo" and c[1] in {"sh", "bash", "cp"} for c in runner.commands))

    def test_prefers_patched_oneform_gtkgreet_when_installed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            patched = workspace.root / "usr/local/bin/gtkgreet-znertia"
            patched.parent.mkdir(parents=True)
            patched.write_bytes(b"patched-gtkgreet")
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner)
            self.assertTrue(report.applied, report.warnings)
            text = workspace.paths.config.read_text(encoding="utf-8")
            self.assertIn(f"/usr/bin/cage -d -s -- {patched} ", text)
            self.assertIn(f"--command {workspace.paths.session_wrapper}", text)

    def test_uses_debian_greetd_account_and_free_vt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner)
            self.assertTrue(report.applied, report.warnings)
            self.assertEqual(report.greeter_user, "_greetd")
            self.assertEqual(report.greeter_vt, 1)
            self.assertNotIn('user = "greeter"', workspace.paths.config.read_text(encoding="utf-8"))

    @mock.patch("installer.lib.graphical_login.pwd.getpwnam")
    def test_auto_detects_debian_greetd_account(self, getpwnam) -> None:
        def lookup(name):
            if name == "_greetd":
                return object()
            raise KeyError(name)

        getpwnam.side_effect = lookup
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner, greeter_user=None)
            self.assertTrue(report.applied, report.warnings)
            self.assertEqual(report.greeter_user, "_greetd")
            self.assertIn('user = "_greetd"', workspace.paths.config.read_text(encoding="utf-8"))

    @mock.patch("installer.lib.graphical_login.pwd.getpwnam")
    def test_auto_detects_legacy_greeter_account(self, getpwnam) -> None:
        def lookup(name):
            if name == "greeter":
                return object()
            raise KeyError(name)

        getpwnam.side_effect = lookup
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner, greeter_user=None)
            self.assertTrue(report.applied, report.warnings)
            self.assertEqual(report.greeter_user, "greeter")
            self.assertIn('user = "greeter"', workspace.paths.config.read_text(encoding="utf-8"))

    @mock.patch("installer.lib.graphical_login.pwd.getpwnam")
    def test_missing_greeter_account_does_not_write_broken_config(self, getpwnam) -> None:
        getpwnam.side_effect = KeyError
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner, greeter_user=None)
            self.assertFalse(report.applied)
            self.assertTrue(report.warnings)
            self.assertFalse(workspace.paths.config.exists())

    def test_installs_packages_if_required(self) -> None:
        state = {name: False for name in PACKAGES}
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            runner = FakeRunner(handler_factory(state))
            report = run_login(workspace, runner)
            self.assertTrue(report.applied, report.warnings)
            self.assertEqual(set(report.packages_installed), set(PACKAGES))
            self.assertTrue(report.service_start_suppressed)
            self.assertTrue(
                any(c[:2] == ("sudo", "apt-get") and "install" in c for c in runner.commands)
            )
            self.assertTrue(
                any(c[:3] == ("sudo", "systemctl", "daemon-reload") for c in runner.commands)
            )

    def test_suppresses_service_start_while_packages_install(self) -> None:
        state = {name: False for name in PACKAGES}
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            policy = workspace.root / "usr/sbin/policy-rc.d"
            base = handler_factory(state)
            observed: list[bool] = []

            def handler(argv):
                if argv[:2] == ("sudo", "apt-get") and "install" in argv:
                    observed.append(policy.exists())
                return base(argv)

            runner = FakeRunner(handler)
            report = run_login(workspace, runner)
            self.assertTrue(report.applied, report.warnings)
            self.assertTrue(report.service_start_suppressed)
            self.assertEqual(observed, [True])
            # The guard must never survive the apt transaction.
            self.assertFalse(policy.exists())

    def test_preexisting_policy_rc_d_is_preserved(self) -> None:
        state = {name: False for name in PACKAGES}
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            policy = workspace.root / "usr/sbin/policy-rc.d"
            policy.parent.mkdir(parents=True)
            policy.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            policy.chmod(0o755)
            runner = FakeRunner(handler_factory(state))
            report = run_login(workspace, runner)
            self.assertTrue(report.applied, report.warnings)
            self.assertFalse(report.service_start_suppressed)
            self.assertEqual(policy.read_text(encoding="utf-8"), "#!/bin/sh\nexit 0\n")

    def test_existing_config_and_environments_backed_up_and_merged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            workspace.paths.config.parent.mkdir(parents=True)
            workspace.paths.config.write_text("[existing]\nx=1\n", encoding="utf-8")
            workspace.paths.environments.write_text("sway\nstart-hyprland\n", encoding="utf-8")
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner)
            self.assertTrue(report.applied, report.warnings)
            self.assertTrue(report.config_backup)
            backup = Path(report.config_backup)
            self.assertEqual(backup.read_text(encoding="utf-8"), "[existing]\nx=1\n")
            environment_backup = workspace.paths.environments.with_name(
                workspace.paths.environments.name + ".znertia-backup"
            )
            self.assertEqual(environment_backup.read_text(encoding="utf-8"), "sway\nstart-hyprland\n")
            self.assertEqual(
                workspace.paths.environments.read_text(encoding="utf-8"),
                f"{workspace.paths.session_wrapper}\nsway\n",
            )
            self.assertFalse(any(c[0] == "sudo" and c[1] == "cp" for c in runner.commands))

    def test_copies_theme_css_from_generated_asset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner)
            self.assertTrue(report.applied, report.warnings)
            self.assertEqual(
                workspace.paths.css.read_text(encoding="utf-8"),
                "/* generated */\n#input-field { color: #D3C6AA; }\n",
            )
            self.assertIn("generated/greetd/gtkgreet.css", report.css_source)

    def test_background_is_theme_svg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner)
            self.assertTrue(report.applied, report.warnings)
            background = workspace.paths.background.read_text(encoding="utf-8")
            self.assertTrue(background.startswith('<?xml version="1.0"'))
            self.assertIn("<svg", background)
            self.assertIn('fill="#000000"', background)
            self.assertNotIn("#2D353B", background)
            # The wordmark is a separate asset; no image data is baked in.
            self.assertNotIn("<image", background)
            self.assertNotIn("data:image", background)
            self.assertNotIn("{{", background)
            self.assertIn("gtkgreet-background.svg.template", report.background_source)

    def test_installs_wordmark_and_references_it_from_css(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            (workspace.home / ".local/share/znertia/theme-system/generated/greetd/gtkgreet.css").unlink()
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner)
            self.assertTrue(report.applied, report.warnings)
            self.assertTrue(workspace.paths.wordmark.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertIn(b"<svg", workspace.paths.arrow.read_bytes())
            css = workspace.paths.css.read_text(encoding="utf-8")
            self.assertIn(f"file://{workspace.paths.wordmark}", css)
            self.assertIn(f"file://{workspace.paths.arrow}", css)
            self.assertEqual(report.to_dict()["greeter_wordmark_path"], str(workspace.paths.wordmark))

    def test_missing_generated_css_renders_repo_template_from_palette(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            (workspace.home / ".local/share/znertia/theme-system/generated/greetd/gtkgreet.css").unlink()
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner)
            self.assertTrue(report.applied, report.warnings)
            text = workspace.paths.css.read_text(encoding="utf-8")
            self.assertIn("#000000", text)
            self.assertIn('"CaskaydiaCove Nerd Font Mono", "Noto Mono", monospace', text)
            self.assertIn("#input-field", text)
            self.assertIn("#clock", text)
            self.assertIn(f"file://{workspace.paths.wordmark}", text)
            self.assertIn(f"file://{workspace.paths.arrow}", text)
            self.assertIn("border-radius: 0", text)
            self.assertIn("#entry-placeholder", text)
            self.assertIn("#input-field image", text)
            self.assertNotIn("#command-selector", text)
            self.assertIn(f"file://{workspace.paths.background}", text)
            self.assertNotIn("{{", text)
            self.assertIn("gtkgreet.css.template", report.css_source)

    def test_missing_generated_css_follows_active_jetbrains_font(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            (workspace.home / ".local/share/znertia/theme-system/generated/greetd/gtkgreet.css").unlink()
            (workspace.home / ".local/state/znertia/theme/state/font").write_text(
                "jetbrains-mono\n", encoding="utf-8"
            )
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner)
            self.assertTrue(report.applied, report.warnings)
            text = workspace.paths.css.read_text(encoding="utf-8")
            self.assertIn(
                '"JetBrainsMono Nerd Font Mono", "Noto Mono", monospace', text
            )
            self.assertNotIn("CaskaydiaCove", text)
            self.assertNotIn("{{", text)

    def test_builtin_fallback_css_follows_active_jetbrains_font(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            (workspace.home / ".local/share/znertia/theme-system/generated/greetd/gtkgreet.css").unlink()
            (workspace.home / ".local/state/znertia/theme/state/font").write_text(
                "jetbrains-mono\n", encoding="utf-8"
            )
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner, repo_root=None)
            self.assertTrue(report.applied, report.warnings)
            text = workspace.paths.css.read_text(encoding="utf-8")
            self.assertIn(
                '"JetBrainsMono Nerd Font Mono", "Noto Mono", monospace', text
            )
            self.assertNotIn("CaskaydiaCove", text)
            self.assertNotIn("{{", text)
            self.assertEqual(report.css_source, "built-in fallback")

    def test_background_without_repo_template_falls_back_to_palette_png(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner, repo_root=None)
            self.assertTrue(report.applied, report.warnings)
            self.assertTrue(workspace.paths.background.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertEqual(report.background_source, "solid palette fallback")

    def test_missing_wordmark_warns_but_installs_background(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            repo = workspace.root / "repo"
            (repo / "src/theme-system/templates/greetd").mkdir(parents=True)
            shutil.copyfile(
                REPO_ROOT / "src/theme-system/templates/greetd/gtkgreet-background.svg.template",
                repo / "src/theme-system/templates/greetd/gtkgreet-background.svg.template",
            )
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner, repo_root=repo)
            self.assertTrue(report.applied, report.warnings)
            self.assertTrue(any("wordmark" in warning for warning in report.warnings))
            self.assertFalse(workspace.paths.wordmark.exists())
            self.assertIn("<svg", workspace.paths.background.read_text(encoding="utf-8"))

    def test_installs_znertia_session_and_seatd_ordering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner)
            self.assertTrue(report.applied, report.warnings)
            desktop = workspace.paths.session.read_text(encoding="utf-8")
            self.assertIn("[Desktop Entry]", desktop)
            self.assertIn("Name=ZNERTIA", desktop)
            self.assertIn(f"Exec={workspace.paths.session_wrapper}", desktop)
            self.assertIn("DesktopNames=Hyprland;ZNERTIA;", desktop)
            wrapper = workspace.paths.session_wrapper.read_text(encoding="utf-8")
            self.assertIn("exec /usr/bin/start-hyprland", wrapper)
            self.assertIn('>/dev/null 2>&1', wrapper)
            dropin = workspace.paths.seatd_dropin.read_text(encoding="utf-8")
            self.assertIn("Wants=seatd.service", dropin)
            self.assertIn("After=seatd.service", dropin)

    def test_patched_gtkgreet_has_labeled_fields_icons_and_no_fixed_session_selector(self) -> None:
        patch = (REPO_ROOT / "src/login/gtkgreet-onestep.patch").read_text(
            encoding="utf-8"
        )
        for fragment in (
            '_("Username")',
            '_("Password")',
            '"avatar-default-symbolic"',
            '"changes-prevent-symbolic"',
            'type == QuestionTypeInitial && gtkgreet->command == NULL',
            'gtkgreet->selected_command = strdup(gtkgreet->command)',
        ):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, patch)
        binary = REPO_ROOT / "system/gtkgreet/gtkgreet-znertia"
        self.assertTrue(binary.is_file())
        self.assertTrue(os.access(binary, os.X_OK))

    def test_dry_run_no_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Workspace(Path(tmp))
            runner = FakeRunner(handler_factory())
            report = run_login(workspace, runner, dry_run=True)
            self.assertTrue(report.dry_run)
            self.assertFalse(report.applied)
            self.assertFalse(any(c[0] == "sudo" for c in runner.commands))
            self.assertFalse(workspace.paths.config.exists())
            self.assertFalse(workspace.paths.css.exists())

    def test_no_sudo_skips(self) -> None:
        runner = FakeRunner(handler_factory())
        report = apply_graphical_login(
            runner=runner,
            privileges=privileges(can_sudo=False),
            logger=quiet(),
            paths=GreeterPaths(config=Path("/tmp/x")),
        )
        self.assertFalse(report.applied)
        self.assertTrue(report.warnings)

    def test_never_raises(self) -> None:
        def boom(argv):
            raise RuntimeError("kaboom")

        report = apply_graphical_login(
            runner=FakeRunner(boom),
            privileges=privileges(),
            logger=quiet(),
            paths=GreeterPaths(config=Path("/tmp/x")),
        )
        self.assertFalse(report.applied)
        self.assertTrue(report.warnings)


if __name__ == "__main__":
    unittest.main()
