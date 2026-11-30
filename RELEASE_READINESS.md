# OMNI-X Release Readiness

Updated: 2026-11-30

## Current recommendation

Not ready for public release. The branch is suitable for continued development testing, not signed distribution or production deployment.

## Evidence

- Windows run `46525224100` for `a06acee` passed ten packaged launch cycles. Reported launch-to-shutdown samples were 9,121, 7,883, 8,629, 9,006, 6,572, 5,574, 6,092, 6,649, 6,087 and 6,588 ms. The executable SHA-256 is `48759E7CFF54C68649E48657F915F71D4F2872A10EAC2A734F66BF3D452C2552`; the ZIP digest is `bf864a4fddbb283468af621e5927d7732ec350d31aed52841b050a7d34a2a79d`. Cold input responsiveness was not measured: UI Automation reported a value mismatch. Cold first-frame marker was 8,115 ms. These results apply to `a06acee`, not the current head.

- Local full Python suite: passed with existing skips.
- Desktop production build: passed.
- Hosted CI/security: passed for `5b4ddde`.
- Hosted Windows installer for `5b4ddde`: run `46444397575` passed build, install/launch smoke and window capture. Artifact SHA-256 is `d2d8cb7b63cf15379b3733b99b5d0e32a3b52e7cfb58af8e2be68c305c3927aa`; it remains unsigned development output. This workflow does not provide ten consecutive launches.
- The Windows workflow now includes ten consecutive packaged launch/readiness/shutdown cycles. The loop is committed but current-head evidence is pending; no pass is claimed until the hosted run completes.
- Earlier hosted Windows runs validated installation, launch, authenticated health, recovery and uninstall on preceding commits; those results are not silently attributed to the current head.

## Release blockers

- Current-head Windows installer smoke and ten-launch evidence.
- Conclusive packaged crash/freeze diagnosis or documented residual acceptance.
- Genuine live-provider streaming/cancellation under an authorised bounded test.
- Cold input responsiveness measurement and performance plan.
- Independent security review of remaining Guardian/Vault/Sandbox gaps.
- Signed provenance and owner-approved release infrastructure.

## Deployment, migration and rollback

No database migration or dependency change was introduced by this documentation update. Development installers remain unsigned. Roll back by reverting the documentation commit(s) and reinstalling the previous development artefact; preserve the user data directory and SQLite backup first. Production deployment is not authorised.

## Owner decisions required

- Authorise any live provider credentials and bounded spend, if desired.
- Decide whether to fund Windows code-signing/release infrastructure.
- Approve acceptance of documented residual risks after independent review.
