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
- No backend endpoints, migrations, financial calculations, or payer deadlines changed. These changes have not been deployed.

## Screenshots

- [Preparation desk, Arabic desktop](preparation-ar.png)
- [Follow-up, Arabic desktop](followup-ar.png)
- [Reply review, Arabic desktop](reply-ar.png)
- [Labeled denied line, Arabic mobile](mobile-record-ar.png)
- [Reply review, Arabic mobile](reply-mobile-ar.png)
