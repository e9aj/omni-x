# OMNI-X user guide (development alpha)

This guide describes the current native Windows-first application. Some
capabilities remain incomplete or unavailable; use the release-readiness
record for the current package and validation status.

## Before you begin

Install only a development installer whose SHA-256 is supplied by the project
owner. The current development installer is unsigned. Do not disable Windows
security protections to run it. See [Installation](INSTALLATION.md) and
[Privacy and local data](PRIVACY_AND_LOCAL_DATA.md).

## Chat and provider use

Choose a connected provider and model in Connections, then use Chat. The
default policy is FREE with paid use disabled. A custom connection's billing
label is user supplied and does not establish its real cost. Review each
provider disclosure before sending private content. API-key usage may be billed
separately from a chat subscription. See [Provider connections](PROVIDER_CONNECTIONS.md).

While a regular saved conversation is running, Queue follow-up stores bounded
text locally. Queued text is inert: load it into the composer and press Send to
start a new request. It does not inherit approvals, provider selection or prior
tool permissions. Automatic queue dispatch, restart continuation and queued
attachments are not available. Temporary Chat does not retain this queue.

Temporary Chat keeps transcript messages in process memory for its selected
inactivity interval, but providers still receive messages that you send and
may retain them under their own policies. It does not sandbox approved local
tools or guarantee secure erasure.

## Tasks and Goal Mode

Task Queue supports explicit tasks, schedules and workflow runs. Inspect the
plan before starting it. Pause, cancel and retry controls remain subject to the
state of an already-claimed operation; external effects are not guaranteed to
be exactly once.

Goal Mode accepts an objective and owner-written acceptance criteria. Each
criterion becomes a bounded milestone. Configure request and estimated token
allowances before starting. Paid inference is off by default and remains
subject to current provider/runtime policy. A completed model response does
not complete the goal: record what you checked and accept the assigned
criterion before the next milestone is queued. This is owner review, not
independent verification or automatic AI planning.

## Workforce and workflows

Saved Workforce teams contain specialist roles, instructions, model choices
and declared local tool scopes. A declaration is not a sandbox: external
agents control their own execution, cost and cancellation. Workflow drafts and
simulations show a bounded plan, not a guarantee of future model behaviour or
cost. Save and run require separate user actions and normal permissions.

## Brain, Hands, Voice and skills

Brain search and notes use local records. Workspace/project filters are
organisation aids, not access-control boundaries. Imported documents and
transcripts remain untrusted content; review provenance before using them in a
prompt. Hands clipboard staging and Voice prompt preparation create drafts;
neither sends content until you explicitly submit it through Chat. Current
Voice playback uses installed device voices. Speech recognition, screen
capture and direct computer control are unavailable unless separately shown as
supported by the current build.

Skills provide instructions, not isolated executable code. Inspect package
contents and permissions before enabling. See [Extension development](EXTENSION_DEVELOPMENT.md).

## Stop, clear and report

Use the visible Stop control for active provider/task work. To remove local
conversation or vault content, use the relevant in-app controls; deleting an
item does not necessarily remove older migration backups. For problems, follow
[Troubleshooting](TROUBLESHOOTING.md) and share only a sanitised diagnostic
export. Do not include credentials, transcripts or private workspace files.
