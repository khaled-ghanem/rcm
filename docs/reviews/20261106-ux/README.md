# Recovery UI and UX review, 2026-11-06

This iteration simplifies denied-line preparation, reply review, and follow-up. The shared detail drawer also receives keyboard and background scrolling fixes. Prior authorization screens were not redesigned in this iteration.

## What changed

- The preparation screen explains the current task and links directly to Follow-up. Selecting a desk displays only that desk's queues and opens its first populated work queue.
- Department tools start collapsed. Missing-document totals and financial estimates are available on demand. Operational deadlines, estimated-date warnings, missing tasks, and next actions remain visible.
- Follow-up filters show the reply lifecycle. Each row names its next action instead of a generic Open button. Staff closure is distinguished from a recorded payer response.
- Reply details start with the current step and a short instruction. Sending instructions open after approval; draft letters open during review. Claim history, evidence, and assistance remain available in disclosures.
- Sending instructions explicitly explain that sending happens in the hospital system and the application records it. Estimated recovery and payer acceptance are distinguished from cash collection.
- Response fields stay disabled until their service line is selected. Reviewer permissions and the existing server authorization rules are preserved.
- Loading, empty, filtered, and failed states have explicit feedback and recovery actions. Late responses to older filter requests cannot replace the latest selected list. Stale rows are hidden during a refresh and after a failed refresh.
- Mobile lists display labeled records with full-width actions. Desk filters scroll within their own container. Search and payer filters stay readable.
- Keyboard opening follows the same action as a mouse click. The modal prevents background scrolling, traps focus among available controls and disclosure summaries, and restores focus after closing.

## Validation

- Frontend suite: 243 tests passed across 27 files.
- Application and public-site production builds passed. Vite still reports the existing bundle-size advisory.
- Added regressions for out-of-order filter responses, failed refresh and retry, staff closure versus payer response, and disabled response fields for unselected service lines.
- Chrome review at 1440 x 1050 and 390 x 844 in Arabic and English. No page errors or document-level horizontal overflow in the reviewed recovery screens.
- Exercised approval, sending registration, selected-line response recording, keyboard focus wrapping, background scroll restoration, and focus restoration against an isolated local database copy using a synthetic tenant. The original database was not mutated.
- The reply drawer also passed horizontal overflow checks at widths 320, 390, and 768 pixels.
- No backend endpoints, migrations, financial calculations, or payer deadlines changed. The owner subsequently authorized publication; deployment verification is recorded below.

## Screenshots

- [Preparation desk, Arabic desktop](preparation-ar.png)
- [Follow-up, Arabic desktop](followup-ar.png)
- [Reply review, Arabic desktop](reply-ar.png)
- [Labeled denied line, Arabic mobile](mobile-record-ar.png)
- [Reply review, Arabic mobile](reply-mobile-ar.png)

## Deployment verification, 2026-11-06

The application release is `eb8ced02c353ff12edabdf42aeccee6ae40ec0f7`, pushed to `teriaq/sessions-intake-2026-11`. Production assets were built from a clean Git archive of that revision with the platform base `/app/` and the existing Teriaq public URLs. Unrelated local drafts and incremental TypeScript state were excluded.

| Installation | Public URL | Published Cairo time | Verification |
|---|---|---|---|
| Demo and public site | https://teriaqhealth.com/app/ and https://teriaqhealth.com/ | 2026-11-06 00:27 | 84 frontend files verified; API healthy and ready; public app, site, and booking configuration HTTP 200 |
| Subscribers | https://app.teriaqhealth.com/app/ | 2026-11-06 00:28 | 44 frontend files verified; API healthy and ready; public app HTTP 200 |

Each host's 251 backend source/configuration files matched the release before publication. This was a static frontend deployment: existing API, model, notification, demo reset, booking, and nginx container IDs stayed unchanged. No database migration or service restart was required.

Assets were published before their entry HTML, and prior hashed assets were retained for already open browser sessions. The public HTML and all nine demo/site JavaScript and CSS bundles, plus all six subscriber bundles, matched the locally built release by SHA-256. Chrome also loaded both public sign-in pages and the public landing page with HTTP 200, no page errors, no failed JavaScript/CSS requests, and no document overflow.

Previous frontend snapshots are retained on the respective hosts for rollback:

- Demo: `~/teriaq-releases/demo-eb8ced02c353-ux/previous-web.tar.gz`
- Subscribers: `~/teriaq-releases/dev-eb8ced02c353-ux/previous-web.tar.gz`

Each release directory also retains the exact committed source archive, frontend artifact, file manifest, previous container/index record, and deployment verification report. Server secrets remained in their existing environment files.
