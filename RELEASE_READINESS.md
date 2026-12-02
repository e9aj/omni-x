# OMNI-X Release Readiness

Updated: 2026-12-02

## Current recommendation

Not ready for public release. The branch is suitable for continued development testing, not signed distribution or production deployment.

## Evidence

- Exact-head hosted results for `4aaecf3` (2 December): CI `46901451662` and Security/compliance `46901451773` passed. Windows Desktop `46901451743` built and installed the unsigned NSIS installer (SHA-256 `D91FAE3A38581343FA1443FFCC8E4E16BB81EE5EBB7CDD7FDB254634B7E2738F`), ten launches passed at 2586, 2615, 2594, 2330, 2622, 2626, 2566, 2608, 2654 and 2305 ms, and the synthetic Brain, Workforce, workflow, cancellation, skill, account, streaming and provider-cancellation journeys passed. The run still failed UI acceptance at sidebar collapse: the pointer-only click did not change the UI, despite the control being present. The test now invokes each sidebar/Mission Control toggle once and checks actual column geometry after the action, avoiding a second click when UIA label updates lag. This latest fix awaits hosted package validation. Hosted cold markers: health 1.78 s, first animation frame 6.75 s, composer 6.77 s, UIA input 11.35 s and value round-trip 107 ms. No visual acceptance is claimed for every page; hosted screenshots remain 1036×780 vs the 1680×940 design reference.
- Follow-up Windows Desktop run `46903700787` for `f33f3c4` built and installed unsigned installer SHA-256 `D91FAE3A38581343FA1443FFCC8E4E16BB81EE5EBB7CDD7FDB254634B7E2738F`, passed ten launches and all preceding synthetic journeys, then failed because the toggle button does not expose UIA `InvokePattern`. CI `46903700968` and Security `46903700919` passed. The harness now uses a single supported activation: `InvokePattern` if present, otherwise keyboard focus plus Space; it then retains the measured width-change and restoration assertions. Hosted verification is still required.
- The first `a4349e5` package run (`46905496896`) confirmed `InvokePattern` was unsupported and reached the keyboard fallback, but the harness encoded Space using invalid `SendKeys` syntax. No toggle action occurred, and the width assertions were not reached. Corrected the key to a literal space and pushed the follow-up; latest-head package verification remains required.
- Exact-head Windows run `46907631451` for `a55dc46` passed installation, ten launches and the pre-toggle journeys. The sidebar physically collapsed and its measured width assertion passed, but WebView2 omitted the compact brand control's `Expand sidebar` name from UIA, blocking expansion. The harness now restores the sidebar through the labelled Settings → Appearance “Expand navigation sidebar” control, and restores Mission Control visibility through the Appearance checkbox; it still verifies both expanded widths. CI `46907631464` and Security `46907631618` passed. Hosted package verification remains pending.
- Exact-head Windows Desktop run `46909966017` for `93f0ce3` passed install, ten launches, the complete sidebar/MC collapse-and-restore geometry checks, and all three Mission Control tabs. It then failed the profile-after-restart assertion because the first-run ChatGPT account check had stopped before seeding the profile. That account check also searched for a raw error hidden inside collapsed Technical details. The harness now seeds the profile before the independent account checks and expands the details disclosure before verifying the remote-revocation message. CI `46909966039` and Security `46909966007` passed. No production UI behavior was changed; current-head packaged validation remains pending.
- Current evidence review: Windows Desktop workflow `46827237608` for `5a717f0` built and installed its unsigned NSIS installer (SHA-256 `DFCEB4B1188376A9712062388C464EA58D196339A052206DAACF8CE93A1EE95A`). Ten packaged launch/close cycles passed at 2589, 2664, 6731, 5684, 4077, 3374, 8000, 4064, 3326 and 3319 ms. The run **failed packaged UI acceptance**: the redesigned navigation uses `Connections` and `Brain`, while the Windows UI script still requested `Integrations` and `Memory`; the capture loop also used old names for Workforce, Task Queue and Hands. Hosted screenshots show the supplied monochrome logo and three-column shell on the Chat view and the Profile/Appearance tabs in Settings, but the captures are 1036×780 and do not establish a full page-by-page design pass against the 1680×940 reference. Authenticated backend readiness was 1390 ms in the supervisor marker (outer workflow observation approximately 1.79 s), composer-ready was 7747 ms, and UIA enabled-input readiness was 12135 ms; the post-readiness UIA value round-trip was 37 ms. This cold-input target remains unmet. CI and Security passed for `5a717f0`; neither substitutes for the failed Windows interaction job. Corrections to the UI selectors, route assertions, screenshot verification and readiness instrumentation are in progress; current-head packaged evidence is pending.

- Follow-up packaged run `46896932968` for `9378724` installed unsigned installer SHA-256 `980FD8558ED6AA7AE9644FB9ABF9EB3F036B14E0AEA60A555A09CB7E5AAC4DFF`, passed ten consecutive launches and rapid close, then failed at step-2 workflow action selection (`Agent` was still selected instead of `Approval`). Brain and Workforce desktop journeys passed. Improved instrumentation measured authenticated health at 1,929 ms, hidden window construction completion at 7,046 ms, first animation frame at 7,479 ms and enabled composer at 7,493 ms. This run narrows the long delay to native window/WebView2 startup before first paint, but does not meet the cold-input target or pass the complete UI journey. CI `46896932950` and Security `46896932943` passed; the Windows workflow for the latest head is pending.

- Pushed head `f9acbec` adds verified UIA value/list-item selection before the workflow editor's bounded keyboard fallback. A follow-up refreshes WebView2's accessibility root while searching for the synthetic sign-out status message. The latest-head CI, Security and Windows package results are pending; the UI journey is not yet accepted.

- Windows Desktop run `46899334695` for `f9acbec` built the unsigned installer (SHA-256 `AE6417E2EA2B47946130C11EE8E35E21459A0BF5137BB33868983D5BCC68BD6D`), passed ten launches and the Brain, Workforce, workflow, workflow-cancellation and skill-inspection journeys, then failed at sidebar collapse. The toggle assertion exposed a double-click fallback in the harness, not a lost navigation route. The latest check performs one pointer activation and verifies the resulting label and column width. Cold startup markers were health 1.436 s, hidden window build completion 5.912 s, first frame 6.186 s and composer 6.200 s; this remains slower than target and comparisons are uncontrolled. CI `46899334429` and Security `46899334432` passed. Full packaged UI acceptance remains pending on the current head.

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
