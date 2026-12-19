# Security Policy

## Project status

ZNERTIA is pre-release and under active development. Security reports are still welcome and appreciated.

## Reporting a vulnerability

**Please do not report security vulnerabilities in public issues, pull requests, or discussions.**

Because this project is hosted under a GitHub organization, the preferred path is **GitHub Private Vulnerability Reporting** (if enabled by the organization/repository owners).

If private vulnerability reporting is not available:

- Contact the ZERO DISPLACEMENT / ZNERTIA maintainers through a private channel controlled by the organization.
- If no private contact channel is listed yet, open a minimal public issue asking for a private security contact **without** disclosing vulnerability details.

> **Maintainer action required:** configure a documented private security contact or enable GitHub private vulnerability reporting before public launch.

## What to include

Please include as much of the following as possible:

- A clear description of the issue and affected component
- Impact assessment (what an attacker can do)
- Affected version/commit/branch
- Reproduction steps or proof of concept (minimal and safe)
- Preconditions (local access required, network position, etc.)
- Suggested mitigation (if known)

## Scope examples (non-exhaustive)

Reports relevant to ZNERTIA may include:

- Unsafe command execution or privilege escalation in installer/bootstrap/deploy code
- Path traversal or unsafe archive extraction
- Signature/checksum verification bypasses
- Unsafe file permissions or ownership handling
- Supply-chain risks in runtime download/verification logic
- Sensitive data exposure in logs/state/artifacts

## Responsible disclosure

- Give maintainers reasonable time to investigate and remediate before public disclosure.
- Avoid destructive testing on systems you do not own.
- Do not access or exfiltrate data that does not belong to you.

## Security notes for users

- Do not run untrusted install scripts as root.
- Inspect installer scripts before execution.
- Prefer verified release artifacts and signed manifests (when public releases are available).
- Use disposable VMs for testing pre-release builds.
