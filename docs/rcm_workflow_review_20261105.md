# Recovery and prior authorization workflow review

Owner authorization: 2026-11-05. Implement the recorded Recovery walkthrough and improve both services without intermediate approval requests. Preserve existing unrelated work. No em dash in new or edited content.

## Working decisions

* Work is assigned by denied service line. A reviewed reply belongs to a claim and round and explicitly identifies the lines it covers.
* Approved replies leave preparation for Follow-up. A partial response must not make unanswered lines look answered. Fully accepted replies remain visible for financial follow-up; adjudication is not cash collection.
* Readiness, timeliness, responsibility and financial outcome are independent. An overdue target never automatically closes a claim or transfers it to the patient.
* Store actual receipt dates separately from decision dates. A historical import date is not the receipt date. Show source, start event and uncertainty of calculated dates. The existing 15-day fallback is an operational target, not a universally verified legal deadline.
* Published CHI sources differ: Executive Regulation 90(13) describes 15 days for supporting documents, while classification AR.10.2 describes 30 calendar days for resubmission. Do not silently resolve this conflict or invent payer extensions. Retain the applicable institution's documented policy and flag missing evidence.
* Separate evidence review from approval, sending and payer response. Preserve clinical desk authority, branch access and independent approval where configured.
* PA model output is pre-submission advice, never an insurer authorization. Operational issue resolution does not change the original model score or certify a request as approved. Put staff work before API diagnostics.
* Clinical excerpts inside recovery replies need the same encryption as their source documents. Existing plaintext records must remain readable and have an explicit re-encryption path.

## Delivery checklist

- [x] Receipt dates and shared deadline provenance
- [x] Follow-up stages and line-level response handling
- [x] Reply review, handoff and permissions
- [x] Recovery navigation, readable tables, document responsibilities, internal-only test tools
- [x] Letter template preview and clinical settings access
- [x] PA desk clarity, permissions and technical disclosure
- [x] Encryption of stored reply evidence and migration support
- [x] Regression tests, builds, desktop and narrow-screen browser review

## Evidence reviewed

* https://portal.nphies.sa/ig/usecase-prior-authorizations.html
* https://portal.nphies.sa/ig/usecases.html
* https://portal.nphies.sa/ig/Claim%20Re-submission%20Guide.pdf
* https://portal.nphies.sa/ig/Requesting%20Additional%20Information%20Guideline%20v1.1.pdf
* https://www.chi.gov.sa/knowledge-center/DocLib/اللائحة%20التنفيذية%20لنظام%20الضمان%20الصحي%20التعاوني%2006%202023م.pdf
* https://www.chi.gov.sa/knowledge-center/AwarenessGuides/دليل%20معايير%20برنامج%20تصنيف%20ضمان.pdf
* https://www.chi.gov.sa/knowledge-center/DocLib/ملحق%20رقم%205%20نموذج%20التسوية.pdf
* https://link.springer.com/article/10.1007/s44250-024-00154-x

Research supports separating preparation, rejection management, accounts receivable and reconciliation. A ten-provider pilot documents variability and missing workflow systems; it does not establish one universal hospital process. Live payer connectivity, licensed clinical criteria and hospital-specific policy verification require actual integrations or supplied evidence and are not simulated as completed features.

## Operational changes

* The Follow-up view groups replies into review, approved for sending, awaiting payer, response received, and closed by a recorded decision. An internal rejection returns to review with a revision action. Stage counts follow the payer filter and branch scope. Overdue counts include open preparation and sending targets as well as payer follow-up targets.
* Every response names the service lines actually answered. Partial responses stay open, and duplicate or unrelated line decisions are refused. A denied remainder can retain an amount accepted previously; the form requires the cumulative accepted amount explicitly.
* Administrative and clinical review authority remain distinct. Four-eyes applies to approval. Preparers can record sending after approval; the original review signature remains intact.
* Reply versions protect the review the person opened, concurrent preparation, refinement and encryption rewrites. Changed replies return a conflict instead of silently replacing newer work.
* Uploaded payer responses respect branch access and retain each line's decision and receipt dates. Missing decision dates are counted as skipped rather than replaced with the upload date. Ambiguous repeated service codes require the item sequence.
* Payer settings accept a resubmission policy reference. Missing receipt or policy evidence keeps the calculated target marked as estimated. Clinical draft cards remain inactive and accessible to the physician's desk. Internal test cases are restricted to the platform administrator in a synthetic workspace.
* PA shows its pre-submission advisory scope, uses the person's service role for edits, keeps request JSON collapsed, masks the API key, and keeps credentials out of the example command.

## Database rollout

Alembic revisions 0029 and 0030 add nullable `claim_decisions.received_on` and `recovery_packages.version`. Older decisions keep an unknown receipt date. The local schema compatibility path adds the same columns idempotently.

`RecoveryPackage.body` now uses the existing encrypted JSON type. With a configured `RCM_DATA_KEY`, new writes are encrypted and legacy plaintext replies remain readable. Existing rows are not silently rewritten on startup. For an existing hospital database, retain a secure backup and run:

```sh
.venv/bin/alembic upgrade head
.venv/bin/python -m rcm.recovery_agent.reencrypt --tenant TENANT
.venv/bin/python -m rcm.recovery_agent.reencrypt --tenant TENANT --apply
```

The first re-encryption command counts matching replies without changing them. Both commands require the configured data key. The applying command rewrites only the selected tenant and prints counts only. Preserve the encryption keys for reads and key rotation. No production database or external payer integration was changed during this review.

## Validation record

Browser review uses a copied local database and a temporary account in a synthetic workspace. Review artifacts are temporary and contain synthetic examples. Verified the real application in Arabic and English at 1440 and 390 pixel widths, including reply review, approval handoff, recording sending, selecting a payer response, and retaining a fully accepted reply for financial reconciliation. The mobile PA worklist table scrolls inside its card; selecting a request moves focus to its details. Reply review also shows every service line and its latest payer decision, with the lines included in the current reply identified.

Migration verification upgraded a fresh SQLite database to head, downgraded to 0028, and upgraded again. Static checks and builds are recorded after the final test run below.

## Review images

Synthetic workspace captures:

* [Recovery follow-up in Arabic](reviews/20261105/recovery-followup-ar.png)
* [Prior authorization overview in Arabic](reviews/20261105/prior-auth-ar.png)
* [Prior authorization worklist on a narrow screen](reviews/20261105/prior-auth-mobile-ar.png)

## Final checks

* Full backend suite: 1321 passed, 3 skipped. Four existing numerical warnings occur in the synthetic text/SVD tests.
* Focused tests of the final receipt, follow-up, concurrency and encryption changes: 13 passed.
* Full frontend suite: 240 passed across 27 files. Final changes to request selection and reply review also passed the affected component suites.
* Ruff and Mypy: passed for all application source, including 244 Python files checked by Mypy. TypeScript and both application and marketing builds passed. Vite retains its existing warning about bundle chunks above 500 kB.
* Migration upgrade, downgrade to 0028 and re-upgrade: passed on an isolated SQLite database.
* Desktop browser review and 12 narrow-screen route/language combinations: no uncaught page errors or document overflow. Mobile request selection moves focus to the selected detail.
* Real browser reply cycle: prepared, reviewed, approved, handed off, marked sent, answered with an explicitly selected line, and retained for financial reconciliation.
* No prohibited long-dash character was added in task changes. Pre-existing unrelated edits were preserved.

This is a source-code delivery and local verification. Existing hospital plaintext replies need the documented tenant-specific re-encryption command after database migration and key configuration. Live payer connectivity, institution-specific policy approval and payment reconciliation remain actual integration and operational steps.

## Deployment after the owner's publish instruction

The owner subsequently authorized commit, push and deployment to both existing servers. The application changes were committed as `8ad4e05`; the existing custom-domain updates were committed as `c922b91`. Both were pushed to `teriaq/sessions-intake-2026-11` on the origin repository.

The deployed code release is `c922b9144fdd091213449468eeb098180591c89f`. Deployment artifacts were built from a clean Git archive of that revision. Local planning drafts, the review ZIP and incremental TypeScript build state were excluded.

| Server | Public endpoint | Database | Verification |
|---|---|---|---|
| Subscribers' platform | https://app.teriaqhealth.com/app/ | 0030 | API healthy and ready; source and published JavaScript match the release |
| Demo and public site | https://teriaqhealth.com/ and https://teriaqhealth.com/app/ | 0030 | API healthy and ready; public site and booking configuration return HTTP 200; source and published JavaScript match the release |

Both installations had used the application's schema initializer rather than Alembic. Their existing table and column names were verified against the complete pre-release metadata before establishing baseline 0028 and applying revisions 0029 and 0030. No older migration was replayed against an unverified schema.

Reply backfill completed with each server's existing encryption key: five replies on the subscribers' server and 89 on the demo server. Both databases passed integrity checks and contained zero plaintext reply bodies after backfill. The demo's existing reset service regenerated its synthetic workspace when recreated with the new image.

Online database backups and an additional quiescent database copy were retained on each host. The demo booking database was backed up separately. Previous API images and source/web snapshots are retained under `~/teriaq-releases/dev-c922b91` and `~/teriaq-releases/demo-c922b91` for rollback. Secrets remain in the servers' existing environment files.

Deployment verification also repeated all 240 frontend tests, 18 focused backend tests, Ruff and Mypy, and built the platform at `/app/` plus the public site. Public HTTP checks returned 200 for both platforms, both API health endpoints, the site and `/v1/site`. The JavaScript downloaded through each public domain matched the locally built release by SHA-256.
