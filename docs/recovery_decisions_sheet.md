# Denial Recovery redesign: the decisions sheet (2026-11-03)

**Approved by the owner on 2026-11-03: A, B and C as recommended; D22 answered** (real data only with the first
customer, in a validation month before the contract, said on the landing page). Still open: D17-D21.

One page to approve before building. Details per item in [recovery_change_plan.md](recovery_change_plan.md) (C-numbers);
reasons in [recovery_redesign.md](recovery_redesign.md). Mark each line **yes / no / change**. My recommendation is in
brackets.

## A. Corrections that are not a choice (official texts or our own rules)

- A1. Never cancel (WI) a claim with a paid item; partial approvals are answered by a Communication per item (NPHIES
  re-submission guide + the IG cancel page). C23
- A2. Official code meanings win over memory: AD-2-5 = late submission; CV-1-5 = urgency criteria not met
  (appealable); CV-1-1 = out of network; SE-1-2 = history of present illness; BE-1-5 = inconsistent with the
  approval. Rounds 2, 5
- A3. The 15 days of art. 90-13 are calendar days. Round 1
- A4. Real patient data only on Kingdom-hosted servers, after a data processing agreement. Round 6
- A5. No copied MCG / InterQual content; criteria cards in our own words with citations. Round 4
- A6. Prepared, submitted, verified recovered, written off and lapsed money are never mixed. C53
- A7. No outcome promises or unmeasured percentages in sales. Round 7

## B. Shape of the service

1. Start from the denial sheet only; any layout, through a column mapper. [yes] C2
2. Two queues: rejections & coding specialist, claims physician; other departments get request sheets. [yes] C22
3. At most three request packets (approvals, prices of the denied codes only, records pull list + bulk drop zone),
   largest money first. [yes] C39
4. Default order: expected money today, starting from expert priors, then each organization's measured rates. [yes] C14
5. Small lines (< 150 SAR, editable) worked in batch. [yes] C5
6. Write-off basket approved by the manager; emergency visits never auto-written-off. [yes] C15
7. CV-1-8 to patient accounts, not an appeal. [yes] C16
8. MN under 100 SAR (editable) never sent to a doctor. [yes] C18
9. Output mode per organization: copy-paste + merged PDF by default, FHIR on request; plus the settlement file. [yes]
   C11, C24

## C. Doctors and the clinical reviewer

10. The claims physician is a role and approves clinical appeals. [yes] C8
11. Treating doctors: a phone link with a PIN (and a printed round sheet), no login; balanced choices per criterion. [yes]
    C9, C42, C43
12. Escalation to the medical director after 48 h without an answer. [yes] C41
13. The reviewer: strong model + PHI scrubber; verdict by rules over the model's criterion findings; verbatim verifier.
    [yes] C28, C33
14. Release gate: 200 labelled real lines, >= 90% agreement, zero unverified statements; supervised in pilots. [yes] C38, C51
15. Payer memory only from each organization's own answers. [yes] Round 4
16. Specialty paths in this order: inpatient days, dental, pharmacy (after the SFDA source is found). [yes] C25-C27

## D. Open, needs the owner

17. Who writes the criteria cards (a claims physician or medical advisor) and the budget.
18. The model and where it runs (Kingdom-hosted preferred; legal opinion before abroad).
19. Kingdom hosting: which provider and when (docs/hosting_ksa.md).
20. Prices and plan shapes (Argon's ranges as input). C55
21. RCM partner workspace now or after the first hospital. [after] C56
22. ~~The first pilot hospital~~ **Decided:** the first customer's contract is preceded by a validation month on their
    data (C46-C51); the Kingdom hosting (19) and the data processing agreement must be ready before that month.

## E. Sprint 1 if A-C are approved (no real data needed)

C2 column mapper (+C29 fields, C40 MRN encrypted), C3 free text (rules), **C23 no-cancel rule**, C22 two queues + payer
desks, C5 small-line batch, C15 write-off basket, C16 patient accounts, C14 priority order, C11 portal output, and the
backlog basics (#1 one rule source, #2 the payer's request, #5 next step first, #10 integration notes folded, #13, #15
sortable lists), with the bench and the test folder rebuilt to post-billing shapes (C1, #12).
