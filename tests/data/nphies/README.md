# NPHIES message examples

Examples from the published NPHIES Financial Services Implementation Guide, copied unchanged except for the file
names. They are what `rcm.adapters.nphies` is tested against.

- Source: https://portal.nphies.sa/ig/package.tgz (package `nphies-fs` 1.0.0, dated 2025-12-03, HL7 Saudi Arabia),
  sha256 `78f02cd955aaeb9d0a82bffa32eca4422dac0e38f5893c87f8233e35509695fb`, downloaded 2026-10-27.
- License: CC0-1.0, as stated in the package's `package.json`.
- The patients, members and organizations in these files are the guide's own made-up examples.

| File | Package file | Message |
|---|---|---|
| claim-response.json | example/Bundle-c2c63768-a65b-5784-ab91-6c09012c3cbc.json | claim-response: ClaimResponse 48100 for claim `req_3085`, two items approved |
| poll-response.json | example/Bundle-c2c63768-a65b-4784-ab91-6c09012c3ab1.json | poll-response holding a priorauth-response message Bundle |
| priorauth-response.json | example/Bundle-c2c63768-a65b-4784-ab91-6c09012c3cbc.json | priorauth-response |
| priorauth-request.json | example/Bundle-a84aabfa-1163-407d-aa38-f8119a0b7383.json | priorauth-request: Claim `req_1124856069` (use preauthorization), one service, the request the two prior-auth responses answer |
| payment-reconciliation.json | example/Bundle-96b80922-b538-4ab3-0176-a80b51242161.json | payment-reconciliation: PaymentReconciliation 90581, one line paying claim `req_29309905401` |
| communication-request.json | example/Bundle-16b80922-b538-4ab3-0176-a80b33242163.json | communication-request about claim `req_1188070` |
| CodeSystem-adjudication-reason.json | CodeSystem-adjudication-reason.json | the 71 official denial reason codes |

None of the guide's examples has a denied item. The tests derive one from `claim-response.json` by setting an item's
outcome to `rejected` and adding an `adjudication.reason` from the adjudication-reason list, which is the element the
guide's `claim-response` profile binds to that list (`ClaimResponse.item.adjudication.reason`, 0..1, required binding).
