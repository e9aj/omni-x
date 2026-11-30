# OMNI-X Master Roadmap

Updated: 2026-11-30  
Branch: `codex/critical-overhaul`

This roadmap is the execution index for the Master Development Directive V2.0. It records scope without presenting fixture tests or documentation as shipped capability.

## P0 — release-blocking foundation

| ID | Area | Status | Next evidence |
|---|---|---|---|
| P0-01 | Native runtime stability and recovery | In progress | Reproduce packaged crash or close the evidence gap with repeated hosted lifecycle runs. |
| P0-02 | Single TaskService ownership | Implemented with residual risks | Maintain hosted multi-process, cancellation and recovery coverage. |
| P0-03 | Genuine provider streaming | Fixture-tested; live-provider blocked | Run only with an explicitly authorised provider and bounded test budget. |
| P0-04 | Windows installer lifecycle | Hosted validation in progress for `5b4ddde` | Record installer hash, ten-launch evidence, smoke results and limitations. |
| P0-05 | Secure execution boundaries | Partially implemented | Guardian/Vault/Sandbox gaps remain; do not claim full isolation. |
| P0-06 | Three-second interactivity target | Not met | Measure cold input responsiveness and profile startup before optimisation. |

## P1 — core product

| ID | Area | Status | Next evidence |
|---|---|---|---|
| P1-01 | Premium monochrome UI and branding | Implemented in current redesign; packaged visual review pending | Review current installer at each major UI change. |
| P1-02 | Brain and governed memory | Deterministic/local features implemented | Validate recovery and privacy boundaries in packaged app. |
| P1-03 | Workflows | Persistent editor, runs, cancellation and scheduling implemented | Add conditional/parallel/checkpoint features only after P0 evidence. |
| P1-04 | Skills and integrations | Catalogue and bounded adapters implemented | Keep external activation explicit and credential-scoped. |

## P2–P4 — deferred expansion

Swarms, federation, Pulse, Arena, Time Machine, Forge, Mesh, Autopilot, Studio, advanced voice, extension marketplace and upstream monitoring remain deferred until P0 release blockers are closed. Each must receive a register entry and isolated acceptance evidence before implementation.

## Operating rules

- Preserve user data and unrelated untracked directories.
- No production release, paid provider use, external account access or signing claims without explicit authorisation.
- Every item requires code, security/privacy impact, tests, limitations and rollback notes in the implementation register and checkpoint.
