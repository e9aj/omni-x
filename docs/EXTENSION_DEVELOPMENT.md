# Skill and extension development

OMNI-X's current Skills surface manages `SKILL.md` instruction packages. It is
not a general executable plug-in loader and does not provide a sandbox for
third-party code.

## Local skill layout

Discovery checks workspace `.omnix/skills/` and `skills/` folders, plus the
user skill directory (`%USERPROFILE%\.omnix\skills` on Windows, or
`~/.omnix/skills` by default elsewhere). A package has a directory with a
`SKILL.md` containing a name, description and instruction body. Keep the
instructions concise, factual and free of secrets.

## Review and enablement

Inspect the complete package before enabling. OMNI-X hashes bounded regular
files and records the reviewed manifest; a content change invalidates the
review. Links/reparse points, hard-linked or non-regular files, undeclared
external skill references and declared dependencies whose integrity cannot be
verified are rejected for enablement. Permissions and credential scopes are
reviewed separately. Disabling a skill prevents future context selection; it
does not erase existing conversations or provider copies.

Skills are untrusted instructions. They do not receive authority from their
own text. Do not include executable scripts expecting them to run: skills are
not an execution environment, and arbitrary Windows command execution remains
disabled until an OS-enforced sandbox is verified. HTTP MCP integrations and
external agents have separate connection, credential and approval controls.

For a product extension proposal, document provenance, licence, dependency
tree, requested permissions, data transfers, update/revocation path and
platform support. Do not auto-download, auto-enable or execute third-party
packages. Preserve applicable licence and attribution notices. See
`MASTER_INTEGRATIONS.md` and `THIRD_PARTY_NOTICES.md` before adapting upstream
code.
