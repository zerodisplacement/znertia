from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP_SOURCE = REPO_ROOT / "bootstrap.sh"
SH = shutil.which("sh") or "/bin/sh"

FALSE_FLAGS = {
    "MOCK_APT_INSTALL_FAIL": "0",
    "MOCK_APT_UPDATE_FAIL": "0",
    "MOCK_GH_AUTH_FAIL": "0",
    "MOCK_GIT_CLONE_FAIL": "0",
    "MOCK_GIT_DIRTY": "0",
    "MOCK_GIT_PULL_FAIL": "0",
    "MOCK_INSTALLER_FAIL": "0",
    "MOCK_NETWORK_FAIL": "0",
    "MOCK_SUDO_V_FAIL": "0",
}


def executable(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)
    return path


class BootstrapScriptTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory(
            prefix="znertia-bootstrap-"
        )
        self.addCleanup(self.temporary_directory.cleanup)
        self.root = Path(self.temporary_directory.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.state = self.root / "state"
        self.repo_dir = self.root / "znertia-source"
        self.mock_log = self.root / "mock.log"
        self.os_release = self.root / "os-release"
        self.standalone = executable(
            self.root / "standalone" / "bootstrap.sh",
            BOOTSTRAP_SOURCE.read_text(encoding="utf-8"),
        )
        self.write_os_release(os_id="debian", version_id="13")
        self.install_mocks()

    def write_os_release(self, *, os_id: str, version_id: str) -> None:
        self.os_release.write_text(
            f'ID={os_id}\nVERSION_ID="{version_id}"\nPRETTY_NAME="Test OS"\n',
            encoding="utf-8",
        )

    def install_mocks(self) -> None:
        # Basic non-privileged tools remain available in restricted-path tests.
        for name in ("cat", "dirname", "grep", "mkdir", "pwd", "tr", "python3"):
            source = shutil.which(name)
            if source is not None:
                (self.bin / name).symlink_to(source)

        executable(
            self.bin / "id",
            """#!/bin/sh
if [ "${1:-}" = "-u" ]; then
    printf '%s\\n' "${MOCK_ID_U:-1000}"
else
    printf '%s\\n' testuser
fi
""",
        )
        executable(
            self.bin / "sudo",
            """#!/bin/sh
{
    printf 'sudo'
    for argument in "$@"; do printf ' %s' "$argument"; done
    printf '\\n'
} >> "$MOCK_LOG"

if [ "${1:-}" = "-v" ]; then
    exit "${MOCK_SUDO_V_FAIL:-0}"
fi
if [ "${1:-}" = "apt-get" ] && [ "${2:-}" = "update" ]; then
    exit "${MOCK_APT_UPDATE_FAIL:-0}"
fi
if [ "${1:-}" = "apt-get" ] && [ "${2:-}" = "install" ]; then
    exit "${MOCK_APT_INSTALL_FAIL:-0}"
fi
exit 0
""",
        )
        executable(
            self.bin / "apt-get",
            """#!/bin/sh
printf 'apt-get must only be called through sudo in bootstrap tests\n' >&2
exit 99
""",
        )
        executable(
            self.bin / "dpkg-query",
            """#!/bin/sh
if [ "${MOCK_CA_CERT_MISSING:-0}" = "1" ]; then
    exit 1
fi
printf 'install ok installed'
""",
        )
        executable(
            self.bin / "git",
            """#!/bin/sh
{
    printf 'git'
    for argument in "$@"; do printf ' %s' "$argument"; done
    printf '\\n'
} >> "$MOCK_LOG"

while [ "$#" -gt 0 ]; do
    case "$1" in
        -c)
            shift 2
            ;;
        -C)
            shift 2
            ;;
        *)
            break
            ;;
    esac
done

if [ "$#" -eq 0 ]; then
    exit 0
fi

command_name=$1
shift

case "$command_name" in
    check-ref-format)
        exit 0
        ;;
    clone)
        if [ "${MOCK_GIT_CLONE_FAIL:-0}" = "1" ]; then
            printf '%s\\n' 'simulated clone failure' >&2
            if [ "${MOCK_PRINT_SECRET_ON_CLONE:-0}" = "1" ]; then
                printf '%s\\n' "${GH_TOKEN:-}" >&2
            fi
            exit 1
        fi
        destination=""
        for destination in "$@"; do :; done
        mkdir -p "$destination/.git" "$destination/installer"
        printf '%s\n' '# canonical installer test double' > "$destination/installer/__main__.py"
        cat > "$destination/install.sh" <<'EOF'
#!/bin/sh
printf 'canonical-installer %s\\n' "$*" >> "$MOCK_LOG"
if [ "${MOCK_INSTALLER_FAIL:-0}" = "1" ]; then
    printf '%s\\n' 'simulated installer failure' >&2
    exit "${MOCK_INSTALLER_EXIT:-1}"
fi
state_dir=${XDG_STATE_HOME:-$HOME/.local/state}/znertia
mkdir -p "$state_dir"
printf '{\\n  "status": "complete"\\n}\\n' > "$state_dir/install-state.json"
EOF
        chmod +x "$destination/install.sh"
        ;;
    remote)
        printf '%s\\n' "${MOCK_REMOTE_URL:-https://github.com/zerodisplacement/znertia.git}"
        ;;
    status)
        if [ "${MOCK_GIT_DIRTY:-0}" = "1" ]; then
            printf '%s\\n' ' M local-change'
        fi
        ;;
    pull)
        if [ "${MOCK_GIT_PULL_FAIL:-0}" = "1" ]; then
            printf '%s\\n' 'simulated pull failure' >&2
            exit 1
        fi
        ;;
    symbolic-ref)
        printf '%s\\n' "${MOCK_GIT_BRANCH:-main}"
        ;;
    rev-parse)
        printf '%s\\n' true
        ;;
esac
""",
        )
        executable(
            self.bin / "gh",
            """#!/bin/sh
if [ "${1:-}" = "auth" ] && [ "${2:-}" = "status" ]; then
    if [ "${MOCK_GH_AUTH_FAIL:-0}" = "1" ]; then
        printf 'authentication failed; token=%s\\n' "${GH_TOKEN:-}" >&2
        exit 1
    fi
    # Bootstrap must suppress this output, especially any accidental secret.
    printf 'token=%s\\n' "${GH_TOKEN:-}"
fi
""",
        )
        executable(
            self.bin / "curl",
            """#!/bin/sh
if [ "${MOCK_NETWORK_FAIL:-0}" = "1" ]; then
    printf '%s\\n' 'simulated network failure' >&2
    exit 1
fi
""",
        )

    def run_bootstrap(
        self,
        *,
        args: tuple[str, ...] = (),
        extra_env: dict[str, str] | None = None,
        restricted_path: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        environment = os.environ.copy()
        environment.update(FALSE_FLAGS)
        environment.update(
            {
                "HOME": str(self.home),
                "XDG_STATE_HOME": str(self.state),
                "ZNERTIA_OS_RELEASE_FILE": str(self.os_release),
                "ZNERTIA_SOURCE_DIR": str(self.repo_dir),
                "MOCK_LOG": str(self.mock_log),
                "MOCK_REMOTE_URL": "https://github.com/zerodisplacement/znertia.git",
            }
        )
        if restricted_path:
            environment["PATH"] = str(self.bin)
        else:
            environment["PATH"] = os.pathsep.join(
                [str(self.bin), environment.get("PATH", "/usr/bin:/bin")]
            )
        if extra_env:
            environment.update(extra_env)
        return subprocess.run(
            [SH, str(self.standalone), *args],
            env=environment,
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
        )

    def output(self, result: subprocess.CompletedProcess[str]) -> str:
        return result.stdout + result.stderr

    def log_text(self) -> str:
        if not self.mock_log.exists():
            return ""
        return self.mock_log.read_text(encoding="utf-8")

    def create_existing_checkout(self) -> None:
        (self.repo_dir / ".git").mkdir(parents=True)
        (self.repo_dir / "installer").mkdir()
        (self.repo_dir / "installer" / "__main__.py").write_text("", encoding="utf-8")
        executable(
            self.repo_dir / "install.sh",
            """#!/bin/sh
printf 'canonical-installer %s\\n' "$*" >> "$MOCK_LOG"
state_dir=${XDG_STATE_HOME:-$HOME/.local/state}/znertia
mkdir -p "$state_dir"
printf '{\\n  "status": "complete"\\n}\\n' > "$state_dir/install-state.json"
""",
        )

    # -- operating-system checks --------------------------------------------

    def test_unsupported_operating_systems_are_rejected_before_changes(self) -> None:
        self.write_os_release(os_id="fedora", version_id="13")

        result = self.run_bootstrap()

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unsupported operating system 'fedora'", output)
        self.assertIn("Debian 13", output)
        self.assertNotIn("sudo -v", self.log_text())

    def test_unsupported_debian_versions_are_rejected_before_changes(self) -> None:
        self.write_os_release(os_id="debian", version_id="12")

        result = self.run_bootstrap()

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unsupported Debian version '12'", output)
        self.assertIn("Debian 13", output)
        self.assertNotIn("sudo -v", self.log_text())

    def test_unsupported_debian_13_is_the_only_supported_version(self) -> None:
        for version in ("13.1", "13trixie", "14", ""):
            with self.subTest(version=version):
                self.mock_log.unlink(missing_ok=True)
                self.write_os_release(os_id="debian", version_id=version)
                result = self.run_bootstrap()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("unsupported Debian version", self.output(result))

    def test_root_user_is_rejected(self) -> None:
        result = self.run_bootstrap(extra_env={"MOCK_ID_U": "0"})

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("do not run bootstrap as root", output)

    def test_missing_sudo_privileges_are_rejected(self) -> None:
        result = self.run_bootstrap(extra_env={"MOCK_SUDO_V_FAIL": "1"})

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("sudo access is required", output)
        self.assertIn("administrative access", output)

    # -- prerequisites -------------------------------------------------------

    def test_missing_prerequisites_are_installed_transparently_through_apt(
        self,
    ) -> None:
        (self.bin / "git").unlink()

        result = self.run_bootstrap(
            restricted_path=True,
            extra_env={"MOCK_APT_INSTALL_FAIL": "1"},
        )

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Installing missing prerequisites through APT", output)
        self.assertIn("git", output)
        self.assertIn("no repositories or unrelated packages are added", output)
        log = self.log_text()
        self.assertIn("sudo apt-get update", log)
        self.assertIn("sudo apt-get install -y --no-install-recommends", log)

    def test_missing_prerequisite_failure_is_not_hidden(self) -> None:
        result = self.run_bootstrap(
            extra_env={
                "MOCK_CA_CERT_MISSING": "1",
                "MOCK_APT_INSTALL_FAIL": "1",
            }
        )

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("could not install required prerequisites", output)
        self.assertIn("ca-certificates", output)
        self.assertIn("no repository settings were changed", output)

    def test_check_required_command_records_missing_package(self) -> None:
        script = """
set -eu
. /dev/null
missing_packages=""
add_missing_package() {
    package_to_add=$1
    if [ -z "$missing_packages" ]; then
        missing_packages=$package_to_add
    else
        missing_packages="$missing_packages $package_to_add"
    fi
}
check_required_command() {
    command_name=$1
    package_name=$2
    if ! command -v "$command_name" >/dev/null 2>&1; then
        add_missing_package "$package_name"
    fi
}
check_required_command git git
check_required_command definitely-not-a-real-command gh
printf '%s' "$missing_packages"
"""
        result = subprocess.run(
            [SH, "-c", script],
            env={"PATH": str(self.bin)},
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("gh", result.stdout.split())

    def test_network_check_is_required(self) -> None:
        result = self.run_bootstrap(extra_env={"MOCK_NETWORK_FAIL": "1"})

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot reach GitHub", output)
        self.assertIn("internet connection", output)

    # -- GitHub authentication ----------------------------------------------

    def test_missing_github_authentication_has_safe_actionable_instructions(
        self,
    ) -> None:
        secret = "never-print-this-github-secret"
        result = self.run_bootstrap(
            extra_env={
                "MOCK_GH_AUTH_FAIL": "1",
                "GH_TOKEN": secret,
                "GITHUB_TOKEN": secret + "-github",
                "ZNERTIA_PRIVATE": "1",
            }
        )

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("GitHub authentication is missing", output)
        self.assertIn("zerodisplacement/znertia", output)
        self.assertIn("gh auth login", output)
        self.assertIn("gh auth status", output)
        self.assertIn("Do not paste an access token into this script", output)
        self.assertIn("read access", output)
        self.assertNotIn(secret, output)
        self.assertNotIn(secret + "-github", output)

    # -- repository cloning and reruns --------------------------------------

    def test_repository_clone_failure_scrubs_credentials_from_tool_output(
        self,
    ) -> None:
        secret = "git-clone-diagnostic-secret-token"
        result = self.run_bootstrap(
            extra_env={
                "MOCK_GIT_CLONE_FAIL": "1",
                "GH_TOKEN": secret,
                "MOCK_PRINT_SECRET_ON_CLONE": "1",
            }
        )

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(secret, output)
        self.assertIn("[REDACTED]", output)

    def test_repository_clone_failure_is_propagated_without_destructive_recovery(
        self,
    ) -> None:
        result = self.run_bootstrap(extra_env={"MOCK_GIT_CLONE_FAIL": "1"})

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("could not clone public repository zerodisplacement/znertia", output)
        self.assertIn("network access to github.com", output)
        self.assertIn("No existing checkout was reset or removed", output)
        log = self.log_text()
        self.assertIn("git", log)
        self.assertIn("clone", log)
        for forbidden in ("reset", "clean", "checkout", "stash"):
            self.assertNotIn(f"git {forbidden}", log)

    def test_default_download_channel_resolves_to_main(self) -> None:
        result = self.run_bootstrap()

        self.assertEqual(result.returncode, 0, self.output(result))
        clone_calls = [
            line for line in self.log_text().splitlines() if " clone " in f" {line} "
        ]
        self.assertEqual(len(clone_calls), 1)
        tokens = clone_calls[0].split()
        clone_index = tokens.index("clone")
        branch_index = tokens.index("--branch", clone_index)
        self.assertEqual(tokens[branch_index + 1], "main")

    def test_public_bootstrap_does_not_require_github_cli(self) -> None:
        (self.bin / "gh").unlink()

        result = self.run_bootstrap()

        self.assertEqual(result.returncode, 0, self.output(result))
        self.assertNotIn("GitHub authentication is missing", self.output(result))

    def test_explicit_development_channel_is_used_for_clone_and_update(self) -> None:
        development = {"ZNERTIA_GIT_REF": "develop", "MOCK_GIT_BRANCH": "develop"}
        first = self.run_bootstrap(extra_env=development)
        self.assertEqual(first.returncode, 0, self.output(first))

        clone_calls = [
            line for line in self.log_text().splitlines() if " clone " in f" {line} "
        ]
        clone_tokens = clone_calls[0].split()
        clone_index = clone_tokens.index("clone")
        branch_index = clone_tokens.index("--branch", clone_index)
        self.assertEqual(clone_tokens[branch_index + 1], "develop")

        self.mock_log.unlink()
        second = self.run_bootstrap(extra_env=development)
        self.assertEqual(second.returncode, 0, self.output(second))
        update_log = self.log_text()
        self.assertIn("pull --ff-only", update_log)
        self.assertNotIn(" clone ", f" {update_log} ")

    def test_existing_checkout_update_uses_fast_forward_only(self) -> None:
        self.create_existing_checkout()

        result = self.run_bootstrap(
            extra_env={
                "MOCK_GIT_BRANCH": "develop",
                "ZNERTIA_GIT_REF": "develop",
            }
        )

        self.assertEqual(result.returncode, 0, self.output(result))
        log = self.log_text()
        self.assertIn("git -C", log)
        self.assertIn("pull --ff-only", log)
        self.assertNotIn(" clone ", f" {log} ")
        for forbidden in ("reset", "clean", "checkout", "stash", "rebase"):
            self.assertNotIn(forbidden, log)

    def test_safe_handling_of_reruns_after_successful_clone_and_install(self) -> None:
        first = self.run_bootstrap()
        self.assertEqual(first.returncode, 0, self.output(first))
        first_log = self.log_text()
        self.assertIn(" clone ", first_log)
        self.assertNotIn(" pull --ff-only", first_log)

        self.mock_log.unlink()
        second = self.run_bootstrap()
        self.assertEqual(second.returncode, 0, self.output(second))
        second_log = self.log_text()
        self.assertIn("pull --ff-only", second_log)
        self.assertNotIn(" clone ", f" {second_log} ")
        self.assertNotIn("reset", second_log)
        self.assertNotIn("clean", second_log)

    def test_dirty_checkout_is_preserved_and_update_is_refused(self) -> None:
        self.create_existing_checkout()

        result = self.run_bootstrap(extra_env={"MOCK_GIT_DIRTY": "1"})

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("local or untracked changes", output)
        self.assertIn("Nothing was reset, cleaned, stashed, or overwritten", output)
        self.assertNotIn("pull --ff-only", self.log_text())

    def test_unrelated_checkout_is_not_overwritten_or_repointed(self) -> None:
        self.create_existing_checkout()
        secret = "https://secret-token@github.com/someone/other.git"

        result = self.run_bootstrap(extra_env={"MOCK_REMOTE_URL": secret})

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("origin pointing to zerodisplacement/znertia", output)
        self.assertIn("No remote URL was changed", output)
        self.assertNotIn(secret, output)
        self.assertNotIn("pull --ff-only", self.log_text())

    def test_existing_unrelated_directory_is_not_replaced(self) -> None:
        self.repo_dir.mkdir()
        marker = self.repo_dir / "user-file"
        marker.write_text("preserve me", encoding="utf-8")

        result = self.run_bootstrap()

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not a Git checkout; refusing to overwrite", output)
        self.assertEqual(marker.read_text(encoding="utf-8"), "preserve me")

    def test_fast_forward_update_failure_does_not_trigger_destructive_recovery(
        self,
    ) -> None:
        self.create_existing_checkout()

        result = self.run_bootstrap(extra_env={"MOCK_GIT_PULL_FAIL": "1"})

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No reset, rebase, force update, or discard was attempted", output)
        self.assertNotIn("reset", self.log_text().replace("No reset", ""))

    # -- canonical installer + completion ------------------------------------

    def test_installer_failure_is_propagated_with_diagnostic_locations(self) -> None:
        result = self.run_bootstrap(
            extra_env={
                "MOCK_INSTALLER_FAIL": "1",
                "MOCK_INSTALLER_EXIT": "37",
            }
        )

        output = self.output(result)
        self.assertEqual(result.returncode, 37)
        self.assertIn("simulated installer failure", output)
        self.assertIn("ZNERTIA installer failed with exit status 37", output)
        self.assertIn("not hidden", output)
        self.assertIn("Diagnostic log:", output)
        self.assertIn("Install journal:", output)
        self.assertIn("install.log", output)
        self.assertIn("install-state.json", output)
        self.assertNotIn("Installation completed successfully", output)

    def test_installer_returning_success_without_completed_journal_is_failure(
        self,
    ) -> None:
        self.create_existing_checkout()
        executable(
            self.repo_dir / "install.sh",
            "#!/bin/sh\nexit 0\n",
        )

        result = self.run_bootstrap(
            extra_env={
                "MOCK_GIT_BRANCH": "develop",
                "ZNERTIA_GIT_REF": "develop",
            }
        )

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("does not report completion", output)
        self.assertNotIn("Installation completed successfully", output)

    def test_successful_execution_uses_canonical_installer_and_reports_reboot(
        self,
    ) -> None:
        result = self.run_bootstrap(
            extra_env={
                "GH_TOKEN": "supersecret-github-token",
                "GITHUB_TOKEN": "supersecret-github-token-2",
            }
        )

        output = self.output(result)
        self.assertEqual(result.returncode, 0, output)
        for progress in (
            "Checking your system...",
            "Preparing installation...",
            "Downloading ZNERTIA...",
            "Installing desktop components...",
            "Verifying installation...",
            "ZNERTIA installation completed successfully.",
        ):
            self.assertIn(progress, output)
        self.assertIn("canonical installer will configure your desktop", output)
        self.assertIn("Reboot required: yes", output)
        self.assertIn("Reboot your computer", output)
        self.assertIn("log in to your new ZNERTIA desktop", output)
        self.assertIn("Diagnostic log:", output)

        log = self.log_text()
        canonical_calls = [
            line for line in log.splitlines() if line.startswith("canonical-installer ")
        ]
        self.assertEqual(len(canonical_calls), 1)
        self.assertIn("--install", canonical_calls[0].split())
        self.assertIn("zerodisplacement/znertia", log)
        self.assertNotIn("curl-pipe", output.lower())

    def test_successful_execution_does_not_expose_credentials(self) -> None:
        secrets = (
            "github_pat_credential_exposure_test_secret",
            "github_pat_second_credential_exposure_test_secret",
            "sudo-password-must-not-appear",
        )
        result = self.run_bootstrap(
            extra_env={
                "GH_TOKEN": secrets[0],
                "GITHUB_TOKEN": secrets[1],
                "SUDO_PASSWORD": secrets[2],
            }
        )

        self.assertEqual(result.returncode, 0, self.output(result))
        output = self.output(result)
        log = self.log_text()
        for secret in secrets:
            self.assertNotIn(secret, output)
            self.assertNotIn(secret, log)

    def test_token_arguments_are_rejected_without_credential_exposure(self) -> None:
        secret = "token-passed-as-argument-secret"
        result = self.run_bootstrap(args=("--token", secret))

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("access tokens and passwords are not accepted", output)
        self.assertIn("gh auth login", output)
        self.assertNotIn(secret, output)
        self.assertNotIn(secret, self.log_text())

    def test_token_equals_arguments_are_rejected_without_echoing_value(self) -> None:
        secret = "token-passed-with-equals-secret"
        result = self.run_bootstrap(args=(f"--github-token={secret}",))

        output = self.output(result)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn(secret, output)
        self.assertNotIn(secret, self.log_text())

    def test_help_does_not_require_system_checks(self) -> None:
        result = self.run_bootstrap(args=("--help",))

        output = self.output(result)
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("Install ZNERTIA on a fresh Debian 13", output)
        self.assertIn("gh auth login", output)
        self.assertIn("No access token needs to", output)
        self.assertIn("be pasted into this script", output)
        self.assertNotIn("Checking your system", output)

    def test_help_reports_main_as_default_branch(self) -> None:
        result = self.run_bootstrap(args=("--help",))

        output = self.output(result)
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("ZNERTIA_GIT_REF", output)
        self.assertIn("(default: main).", output)
        self.assertNotIn("(default: develop).", output)

    def test_posix_shell_syntax(self) -> None:
        result = subprocess.run(
            [SH, "-n", str(BOOTSTRAP_SOURCE)],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_script_is_executable(self) -> None:
        self.assertTrue(BOOTSTRAP_SOURCE.is_file())
        self.assertTrue(os.access(BOOTSTRAP_SOURCE, os.X_OK))

    def test_no_curl_pipe_shell_or_unsafe_git_recovery_in_script(self) -> None:
        source = BOOTSTRAP_SOURCE.read_text(encoding="utf-8")
        self.assertNotIn("curl |", source)
        self.assertNotIn("curl|", source)
        self.assertNotRegex(source, r"curl[^\n]*\|[^\n]*(sh|bash)")
        for forbidden in (
            "git reset",
            "git clean",
            "git checkout",
            "git stash",
            "git pull --rebase",
            "git push",
            "--allow-unauthenticated",
            "--allow-insecure-repositories",
            "GH_TOKEN=",
            "GITHUB_TOKEN=",
            "gh auth token",
        ):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
