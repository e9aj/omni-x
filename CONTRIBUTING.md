# Contributing to OMNI-X

Before making a substantial change, read `AGENTS.md`, `SECURITY.md` and the
security documents under `docs/security/`. Run `python scripts/run_isolated_tests.py`;
the launcher disables automatic third-party pytest plugins and isolates default
user paths before pytest starts. This is not an OS sandbox. For desktop
changes run `npm run typecheck` and `npm run build` from `desktop/`.

Never commit credentials, private data, generated sidecars, installer binaries
or unreviewed third-party code. Keep provider routing, FREE mode, credential
storage, permissions, SQLite persistence and audit history under OMNI-X control.
Distinguish deterministic tests from live provider evidence and explain
migrations, dependencies, security impact and rollback in pull requests.
