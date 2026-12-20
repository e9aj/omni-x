# Workforce review index migration

The rejected-proposal inbox uses two additive SQLite indexes to avoid scanning
the event history for each entry and to page proposals by creation time and ID.
No proposal, event, permission or instruction content is changed.

On an existing database without these indexes, the normal migration gate first
creates a private, integrity-checked database backup. Index creation can take
time and additional disk space on a large database. Keep the backup private.
If migration fails, stop OMNI-X and retain the database and backup for review.

For source rollback, stop OMNI-X and use the previous compatible build with the
current database. SQLite can ignore the additional indexes. A full data restore
requires the owner to verify the backup with `PRAGMA integrity_check` and restore
it to a new private path. Restoring discards subsequent changes, so never replace
a live database or choose a backup automatically.

The [synthetic benchmark](../../scripts/benchmark_workforce_review_indexes.py)
compares identical lookup results over 100,000 events and 5,000 proposals. It
measures local SQLite lookup time, not provider or user-interface latency.
