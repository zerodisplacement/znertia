# Changelog

All notable changes to this project should be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project aims to follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html) once public releases begin.

## [Unreleased]

### Added
- Public-launch documentation and repository/community metadata files (README overhaul, contributing/support/security/conduct/changelog/templates, CI workflow, launch checklist).
- Canonical configuration tree at `~/.config/znertia/config`, validated Setup index, and a single Walker `Setup` menu that opens editable override files (or the live path for managed files) in the configured editor.
- Modular Hyprland configuration with a stable live entrypoint shim and preserved theme-system managed colours.
- First-party configuration overrides: versioned defaults, a user-owned `~/.config/znertia/overrides/` tree, and deterministic effective files composed with explicit Hyprland-append, JSON-merge, TOML-replace, and text-replace strategies. Overrides survive upgrades and are never written or deleted by deployment.

### Changed
- Installation/testing/release documentation aligned with current repository implementation and pre-release status.

### Notes
- No public ZNERTIA release has been published yet.
- Previous commits exist in Git history; this changelog starts formal tracking at the public-launch preparation stage.
