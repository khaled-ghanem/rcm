# Who sees what: customers, subscriptions, branches and roles

Decided with the owner on 2026-10-27 after a review of how B2B SaaS separates what a customer bought from what a person
may do (sources at the end). Builds on docs/admin.md (owner console vs each customer's admin console).

## Three questions, three owners

Every request answers three questions, each owned by someone else:

| Question | Name | Who decides | Where |
|---|---|---|---|
| What did the customer buy? (services, branches, seats, features, price) | entitlements | Teriaq's owner | `subscriptions`, the price book |
| Where? (which branches each service covers) | scope | the owner sets how many, the customer's admin picks which | `subscriptions.sites_limit` / `site_ids` |
| Who does what inside the customer? | roles | the customer's admin (and branch admins for their branch) | `user_accounts.role`, `.service_roles`, `.sites` |

A call passes only when all three agree (`rcm.subscriptions.access.enforce`, `rcm.admin.branches`).

## The owner and the admins

- **Owner (Teriaq)**: the commercial relationship: customers, the price book, subscriptions and their branches, seats,
  contract price, features, models, support access (with the customer's permission), the platform's audit. Never the
  customer's patient data.
- **Organization admin (the customer)**: everything inside the organization: people and their roles, branches, security
  (two-step sign-in, the organization's own sign-in, networks), payers, rules, integrations, which branches each service
  covers (within what was bought), the four-eyes setting. Never the plan, the limits or the price.
- **Branch admin**: the people and the details of their own branches only (invites staff to them, sets their service
  roles, suspends them, the branch's network ranges); never the organization's security, keys, payers, rules or anyone
  outside their branches.

## Customers

A customer is an **organization** of a kind: hospital, medical complex (polyclinic), clinic, laboratory, radiology centre,
group, other (`tenants.kind`). It has branches (sites). The word "hospital" is kept only where the kind is a hospital.

## Price book and quotes ("smart pricing")

- One monthly **"from" price per service per branch** (the price book, set by the owner; shown as "starting from").
- Discounts, all editable: **bundle** by the number of services (2: 10%, 3: 15%, 4+: 20%), **branches** graduated (the
  first at full price, the 2nd-5th -10%, 6th-10th -15%, 11th on -20%), **annual** payment (-15%).
- The owner console prices a customer's selection (services x branches x monthly/annual) and writes the agreed number
  on each subscription (`monthly_price`): the contract decides the real price, the book only starts the conversation.

## Subscriptions and branches

- A subscription (organization x service) allows a number of branches (`sites_limit`; none = all) and, within it, the
  customer's admin chooses which (`site_ids`). Until they choose, the first branches (by age) are covered.
- Data follows: a service's lists, uploads and Insights cover only its branches. Data filed for the whole organization
  (before branches existed) stays visible to people who see every branch.

## Roles per service

| Service | Roles (low to high) | The top role may also |
|---|---|---|
| Denial Recovery | viewer, preparer, physician, approver | approve and reject replies within the appropriate desk |
| Claim Check | viewer, user | |
| Prior authorization | viewer, user | |
| Documentation & coding | viewer, coder, clinician | approve the codes (a clinician ticks ICD-10-AM) |
| Insights | viewer, user | |

A person's account: `role` (viewer | operator | branch_admin | admin), `sites` (their branches) and `service_roles`
(service -> role; absent service = no access). Accounts made before service roles keep their old meaning (an operator
has every top role of their services, a viewer views). Templates fill the map: claims officer, recovery approver
(finance), clinician, coder, viewer.

## Four eyes (optional)

An organization may require that the person who prepared a recovery package is not the one who approves it
(`config_json.recovery.four_eyes`, the admin's choice; off by default for one-person clinics). Enforced on the server. After approval, recovery preparers may record sending. Recording sending preserves the reviewer and approval time.

## Built (2026-10-27)

- Data: `tenants.kind`, `platform_settings` (key -> JSON; the price book under `pricing`), `user_accounts.service_roles`,
  `invitations.service_roles`, `subscriptions.sites_limit` / `site_ids` / `monthly_price` / `billing` (alembic 0023 and
  `session.ADDED_COLUMNS`).
- Code: `rcm/subscriptions/pricing.py` (PriceBook, quote; every line rounded half up to a whole unit before adding, so
  the lines, the monthly total and twelve months agree), `rcm/subscriptions/roles.py` (LEVELS, TOP_ROUTES, templates,
  `effective`), `rcm/subscriptions/access.py` (`enforce` refuses a service the person has no role in, 403
  `service_not_assigned`, and a top-role route below the top role, 403 `service_role`), `rcm/admin/managers.py` (what a
  branch admin manages: staff of their own branches; 403 `branch_scope`), `rcm/admin/branches.py` (`covered`, `reach`).
- API: `/v1/owner/pricing` (GET / PUT), `/v1/owner/pricing/quote`, PUT `/v1/owner/tenants/{id}` {name, kind};
  `/v1/admin/subscription` (managers), PUT `/v1/admin/subscription/{service}/sites` (409 `sites_limit` / `sites_all`),
  PUT `/v1/admin/settings/recovery` {four_eyes} (409 `four_eyes` when the preparer approves). `api/plan_routes.py`.
- Web: `/owner/pricing` (book + quote), the smart price under each subscription's terms, the organization's kind;
  `/admin/subscription` (read-only for a branch admin); service roles in the accounts table and the invitation form
  (`components/admin/ServiceRoles.tsx`); buttons follow `shared/roles.ts` (a preparer sees "waiting for an approver").
  A branch admin signs in at the admin door (`auth.isManager`) and sees accounts, branches and activity only; their
  own row is shown, never changed.
- Found in QA: the web's admin-console guard admitted `admin` only, so a branch admin bounced to the sign-in page; the
  smart price showed fractions; "1 branches" (counts now read "Branches: 1" like the Arabic).

## Sources

- Entitlements apart from RBAC: PropelAuth "Guide to RBAC for B2B SaaS"; Frontegg "Entitlements"; Revenera
  "Customer entitlement management vs IAM"; Auth0 "B2B SaaS identity challenges".
- Admin roles with least privilege (billing apart from global admin): Microsoft Learn "About admin roles".
- Maker-checker: Wikipedia "Maker-checker"; xtrm "Maker-checker workflow mistakes".
- Pricing benchmarks: Monetizely (RCM and multi-location pricing), IntuitionLabs (claim scrubbing), Mobius / JAMA
  Health Forum (AI scribes), Sprypt (multi-location), AHA (recovery contingency fees).


## 2026-10-27: the two offers in the price book

Recover (Denial Recovery + Denial Insights) and Prevent (Claim Auditor + Claim Check + Documentation & coding) are
named in the book. A selection that is exactly one offer takes that offer's extra percentage after the bundle discount
(the owner sets it; default 0). `POST /v1/owner/pricing/quote` accepts `{offer, branches}` and every quote says which
offer it is. The owner's pricing page edits both percentages and prices an offer in one click.
