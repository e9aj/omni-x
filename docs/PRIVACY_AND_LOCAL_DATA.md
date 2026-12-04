# Privacy and local data handling

This is an implementation summary, not a privacy policy, legal assessment or
provider retention guarantee. The owner must determine the applicable data
controller, jurisdiction, lawful bases, notices, retention and processor terms
before a public release.

## Local storage

On Windows, the default application data directory is `%APPDATA%\OMNI-X`.
The SQLite database stores saved conversations, task/job records, settings,
Workforce and workflow configuration, learning reviews, goal checkpoints and
the inert saved-chat queue. SQLite content is not encrypted by OMNI-X. Migration
backups can retain older copies after an item is changed or deleted.

The default Brain vault is under the user's home directory at `OMNI-X\Brain`.
User-created notes and explicit imports remain until removed. Brain project
folders and workspace profiles do not create separate access-control
boundaries. Device-local prompt drafts and appearance/profile preferences may
also be stored by the WebView; do not put credentials in them.

Windows credentials are protected with DPAPI. New non-Windows fallback
credentials use AES-GCM with `OMNIX_MASTER_KEY`; this is a development fallback,
not an OS keyring. Older fallback records are upgraded when read. Rotate
high-value credentials after upgrading from a version that used the old format.

## Data sent externally

Chat, Council, provider probes, custom connections, external-agent delegation
and approved public-page retrieval can transmit the text or URL shown in the
relevant confirmation. Providers and external runtimes apply their own
processing, retention, billing and cancellation rules. OMNI-X cannot promise
that they delete data. No provider should be assumed free based only on its
label.

Temporary Chat limits transcript persistence inside OMNI-X, but does not
control provider retention, OS memory/page files, crash dumps, explicit local
tool writes or generic task/usage records. It is not a secure-erasure mode.

## Diagnostics and deletion

Review exports before sharing. Never include credential values, raw logs,
private conversation content or unrelated files. Deleting a record from the
live database may not remove migration backups, OS snapshots or provider-side
copies. Back up the application data directory before uninstall if local work
must be retained; a supported portable encrypted application backup/restore
journey is not yet available.

Document extraction and selective Brain imports are confined to a dedicated
OMNI-X workspace. On Windows the default is
`%LOCALAPPDATA%\OMNI-X\workspace`; on other platforms it is inside the OMNI-X
data directory. Packaged builds do not use the application installation
directory as a writable workspace. Changing this default does not move or
delete files previously placed elsewhere.
