# Working on Teriaq

Read `CLAUDE.md` for the stack and repository map, then the relevant product document. Current commercial readiness
is tracked in `docs/commercial/20261107/b2b_readiness_ar.md`. Historical notes are not proof of a production control.

- Keep the demo on the default `suite` product profile. Independent products use separate deployments, databases,
  file stores, secrets and domains. Do not repurpose the demo as staging for real patient data.
- Use one normalization path. Do not introduce outcome leakage, train on holdouts, or present synthetic claims
  probabilities as validated predictions. Real-data model evaluation is a release gate.
- Recovery needs a human approval and verifiable evidence for each assertion. A payer's acceptance is different
  from actual cash collection. Preserve partially paid claims and the four-eyes policy.
- Every authenticated data operation needs tenant, branch, subscription and role checks. API clients need their own
  organization identity. Never accept a caller's tenant field as authorization. Test denied access when changing this.
- Keep secrets outside Git, output, frontend bundles and logs. Never print `.env`, tokens, patient data or credential
  values. Clinical content may be stored only through the existing encryption and protected storage paths.
- Operational logs use route templates; secret doctor links and claim references must not appear in logged URLs.
- New product deployments deny services without explicit subscriptions in production. New unrelated routes remain
  unavailable until added to their product's route policy. Check dispatch and OpenAPI when changing a boundary.
- Review authorization, isolation, sensitive data handling and migration impact before releases. Run the checks
  appropriate to the changed paths. Test approvals, outcomes and financial reconciliation when those flows change.
- Do not claim daily backups, restore success, staging, monitoring, Saudi hosting or compliance without operational
  evidence. Release checklists must distinguish code from configured and tested infrastructure.
- User-visible text needs Arabic and English, with RTL preserved. Do not introduce em dash or en dash characters.
- Prefer an audited administration flow for routine changes. Emergency production access needs a recorded reason,
  minimal scope and follow-up; never hide a manual intervention from the audit trail.
