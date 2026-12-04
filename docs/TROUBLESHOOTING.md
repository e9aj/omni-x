# Troubleshooting

## Desktop does not become interactive

The packaged Windows workflow has recorded accessible-input times well above
the three-second target. Restart once and inspect the generic backend status
and application error details. Do not repeatedly launch a frozen build if its
owned backend remains active. The original freeze/crash root cause is not
conclusively established, and cold WebView startup remains a release blocker.

## Installer blocked by Windows

The development package is unsigned. Do not disable Smart App Control,
AppLocker, Defender or other protections. Use only an owner-authorised isolated
test machine/VM and verify the exact installer SHA-256 supplied for that build.
If no current checksum is published by the owner, do not run the installer.

## Backend unavailable

The desktop starts a managed local backend and checks it with authenticated
loopback health. Fully close OMNI-X and reopen once. Do not kill unrelated
Python processes or manually expose the backend port to the network. If the
problem continues, keep the generic error text and report the app version,
Windows version and whether restart changed the result.

## Provider does not respond

Check the selected connection, model availability, account state and network.
Provider identity, subscription inference eligibility, quota and billing may
remain unknown. A plan login does not prove inference access. Strict Free blocks
unknown-cost routes. Do not paste a key into an issue or diagnostic export.

## Brain import or file access fails

Use a regular local file inside the configured workspace, within the screen's
document-size limit. On Windows the default workspace is
`%LOCALAPPDATA%\OMNI-X\workspace`; packaged builds do not read user documents
from the installation directory. Re-preview the file if it changed. A rejected
path, reparse point or changed hash is a security check; do not work around it
by copying private files into the application directory.

## Skill does not enable

Inspect the complete package again. Package edits, links, unsupported file
types, undeclared external skill references and unverifiable dependencies can
invalidate enablement. Skill content is untrusted instructions and cannot
grant permissions.

## Local data recovery

Do not overwrite the live SQLite database with an old copy. Preserve the
application directory, then follow the documented restore-to-new-path process
for a verified database backup. OMNI-X does not yet offer complete encrypted
portable backup/restore for all product data. See [Privacy and local data](PRIVACY_AND_LOCAL_DATA.md).

## Sharing diagnostics

Review a diagnostic export before sending it. Remove credentials, prompts,
transcripts, local paths and unrelated files. Do not attach raw databases,
secret stores, crash dumps or the full application-data directory.
