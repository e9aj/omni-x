# Gateway model evidence migration

OMNI-X records new model probes against a SHA-256 fingerprint of the configured
gateway origin and base path. Credentials, URLs and prompts are not included in
the scoped evidence. Availability, bounded latency samples and tool-probe results
are kept separately for each gateway and model. Evidence describes observed
availability, not answer quality or free pricing. Current provider policy and
catalogue checks remain authoritative.

The additive `gateway_model_health` table starts empty. Existing `model_health`
rows remain available as historical records and are never attributed to a
gateway. A new explicit probe is needed for current gateway evidence. Changing
the gateway leaves the previous gateway’s evidence intact. No probe or inference
is triggered by migration or by reading the Models screen.

Before opening an existing database that lacks the table, the existing migration
mechanism makes a unique, integrity-checked SQLite backup next to the database.
Keep that backup private because it contains the full database. If migration
fails, stop OMNI-X and preserve both the database and backup for inspection.

For rollback, stop OMNI-X and retain the current database. The previous build can
ignore the additive table. If a full data rollback is necessary, verify the
backup with SQLite `PRAGMA integrity_check`, restore it to a **new** private
database path and validate it before selecting it for use. Never overwrite a
live database. A full restore discards changes made after the backup, so the
owner must decide which copy to retain.
