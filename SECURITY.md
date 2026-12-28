# Security Policy

ZNERTIA 1.1 is the current stable release. Security reports are welcome and appreciated.

## Reporting a vulnerability

**Please do not report security vulnerabilities in public issues, pull requests, discussions, or social media.**

Report vulnerabilities privately through **GitHub Private Vulnerability Reporting**:

1. Open the repository on GitHub.
2. Go to the **Security** tab.
3. Click **Report a vulnerability**.

If Private Vulnerability Reporting is unavailable to you, contact the ZERO DISPLACEMENT organization owners privately through GitHub without disclosing vulnerability details publicly.

## What to include

Please provide as much of the following as possible:

- A clear description of the issue and the affected component
- Impact assessment (what an attacker can do)
- Affected ZNERTIA version/tag, update channel, and Debian version
- Reproduction steps or a minimal proof of concept
- Preconditions (local access required, network position, privileges needed)
- Suggested mitigation if known

## Scope examples

Reports relevant to ZNERTIA include:

- Unsafe command execution or privilege escalation in the installer, bootstrap, deployment, or update helper
- Path traversal, symlink attacks, or unsafe archive extraction
- Signature or checksum verification bypasses
- Incorrect permissions or ownership handling in privileged operations
- Supply-chain risks in runtime download or verification logic
- Sensitive data exposure in logs, state files, or release artifacts
- Update rollback or staging weaknesses

## Responsible disclosure

- Give maintainers reasonable time to investigate and remediate before public disclosure.
- Avoid destructive testing on systems you do not own or have permission to test.
- Do not access or exfiltrate data that does not belong to you.

## Security notes for users

- Download ZNERTIA from the official website and verify the ISO checksum.
- Verify stable release signatures using the pinned key in [`deploy/keys/release-signing-key.asc`](deploy/keys/release-signing-key.asc).
- Review installer scripts before running them on a system with important data.
- Keep backups of important data before installing or changing filesystems.
- Do not paste passwords, tokens, or private keys into issues or logs.
