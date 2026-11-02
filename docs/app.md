# The Teriaq app: the site, the services, the admin console

Redesigned 2026-10-24 at the user's request ("a first page with the logo and the services, each service its own
page, the admin a separate sign-in, recovery up front, simple and self-explaining, a page to upload files"). Before
building, best-in-class sites were studied in a headless browser (Abridge, Candid Health, AKASA, Linear; in Arabic
Tabby, Foodics): a large plain headline, a true picture of the product instead of stock art, two buttons only, then one
section per product. Phase 5 (2026-10-23) built the pages this frame now holds.

## Structure (web/src/App.tsx, SignedInRoutes.tsx, products.ts)

| Path | Who | What |
|---|---|---|
| `/` | everyone | HomePage: hero with the live recovery-agent picture, the five services (Denial Recovery first and largest), how it works, trust, call to action, footer. Signed in, its buttons open the services directly |
| `/login`, `/admin/login` | everyone | LoginPage: two doors. The admin door accepts administrators only and opens the console |
| `/upload` | signed in | gone since 2026-11-02: `/upload?type=X` lands in the intake of the service that reads X (`templates.INTAKE`) |
| `/recovery`, `/recovery/queue`, `/recovery/cases` | recovery | the two-step workspace (TriagePanel: intake, then the worklist; TriageDrawer), the agent's queue (RecoverPanel + PackageDrawer) and the cases from answer files (RecoveryPage) |
| `/prior-auth`, `/prior-auth/worklist[/:id]`, `/prior-auth/live`, `/batches/:id` | prior_auth | overview (TodayPage), correction list, Live API, a file's result |
| `/claims` | claims | the claim check (CheckPanel) |
| `/documentation`, `/documentation/codes` | documentation | dictation, service-code mapping (CodesPanel) |
| `/insights` | insights | IntelligencePage |
| `/admin`, `/admin/users`, `/admin/payers`, `/admin/rules`, `/admin/names`, `/admin/samples`, `/admin/model` | admin console session | AdminLayout: dark bar, tabs; accounts + API keys, payers, rules studio, names review (+ saved mappings), dictation samples, model |

Old paths redirect (`/worklist`, `/files`, `/live`, `/intelligence`, `/dictation`, `/model`, `/review`,
`/claims?tab=`). The services (`products.ts` SERVICES) are `recovery`, `prior_auth`, `claims`, `documentation`,
`insights`; `/v1/me` lists the tenant's (a tenant whose config names `claims` also gets `recovery`, which used to be
part of it). A service the tenant lacks is not offered and its paths go home. The signed-in routes are a lazy chunk:
the home and sign-in pages load 328 KB of script instead of 574 KB.

* **Header** (`components/site/SiteHeader.tsx`), one for the site and the app, no side panel: the logo (home), the
  services menu (Recovery featured), the upload button (operators and admins), the language, the account menu (the
  admin console for an admin-console session). Over the home hero it is see-through until the page scrolls. Under
  900 px a menu sheet (rendered at the body: the header's backdrop filter would otherwise hold it).
* **Service pages** (`components/site/ServicePage.tsx`): breadcrumb, icon, name, one-line promise, the main action
  (gold for Recovery), the views as tabs; the page content below. Inner page titles are `h2.view-title`.
* **Sign-in** (`auth.tsx`): `POST /v1/auth/login` (or `/v1/auth/demo`) -> the JWT is kept in localStorage
  `rcm.session` with its expiry; a 401 first renews the session from the refresh cookie (`client.request`, one
  renewal shared by the calls that failed together) and retries; only when that fails does the app sign out and the
  sign-in page say the session ended (docs/admin.md, Sessions).
  The dev token is no longer used by the web app.
* **Vignettes** (`components/site/Vignettes.tsx`): small true-to-life pictures of each service's screen, in both
  languages, decorative (aria-hidden). The hero one animates the agent (reduced motion: the last step, still).

## Design system (styles.css tokens, site.css)

* Mark: an antidote drop holding a check whose stroke breaks out of it (`brand/Logo.tsx`, `public/favicon.svg`),
  gradient `#1FC2AE` -> `#0A5C63`; it never mirrors. The lockup shows the name in the interface language with the
  other script beneath.
* Type: Readex Pro for headings and the wordmark, IBM Plex Sans Arabic for text (both self-hosted via @fontsource).
* Colour: teal for action, gold (`--gold`, `.btn-gold`) for money won back and the flagship, night tones for brand
  surfaces (hero, sign-in panel, admin bar, the Recovery card and empty state), status colours only for status; a dark
  scheme under `prefers-color-scheme`.
* Every rule uses logical properties, so Arabic and English share one stylesheet. Checked in headless Chrome at 1440
  and 390 px, Arabic and English, light and dark, with a sweep for sideways overflow on every page (it found a
  `.sr-only` label escaping a scrolled table, which widened phone pages in Arabic: `.sr-only` now pins
  `inset-inline-start`, and `.table-wrap` is positioned).

## Each service is its own workspace (2026-11-02)

The services are sold and used apart, so nothing is uploaded "for the platform". Each service page starts with its own
intake (`components/Intake.tsx` IntakeCard: open and large while the service has nothing, a one-line bar saying what is
loaded once it has, `#intake` opens it from the header's main button) and its own template (`shared/templates.ts`):

* Recovery: step 1 the denied claims file, one drop that reads NPHIES ClaimResponse JSON or Excel / CSV by extension
  (`claims/ClaimsFileDrop.tsx`), approvals and coverage as optional extras; no clinical paper here. Step 2 the
  worklist: four numbers from the loaded lines (total denied, recoverable = all but closed, ready now, waiting for
  one paper; none before data), tabs All | Ready now | Needs one paper | Not recoverable (| A person decides when any),
  one action per row (ready: approve the fix / generate the letter; one paper: upload the paper; else open). The
  drawer of a line that needs a paper opens on "only one paper is needed for this line", the drop reads it at once
  (stage 2) and shows the justification + Communication or the question to the doctor; a ready line's drawer leads
  with the recommended fix. The demo organization says uploads are off and offers "open a sample line".
* Prior authorization: the draft requests file (UploadPage embedded) and recent files on the overview.
* Claim Check: the unbilled claims (drafts) above the checker. Insights: the payer answer files. Documentation:
  the dictation itself.

The header (`AppHeader.tsx`, class `app-bar`) is teal-navy with the person's services as tabs (`svc.<id>.short`); no
upload button and no services dropdown. The platform's surface (`.app-shell`, last block of site.css): flat white cards
on slate, 1px borders, teal for action, status colours only for status, tabular figures; the marketing site keeps its
look. New classes are named by feature (`tri-work-*`, `intake-*`, `wl-*`, `kpi-strip`): `.worklist-head` already
belonged to the prior-auth correction list.

## Overview (`/prior-auth`, TodayPage)

From the newest finished audit batch: how many requests still need a correction and the money at risk, the action most
of them need, the five requests to start with (most money at risk first), files being checked, and (when the tenant
has Insights and payer answers) the denial rate of the last three complete months. Nothing on it is sample data.

## The correction list (`/prior-auth/worklist/:id`, `GET /v1/batches/{id}/requests`, `PUT /v1/batches/{id}/marks`)

The batch report is per line; people correct requests. `rcm/batch/worklist.py` groups the lines file by request and
keeps a request when one of its lines is yellow or red, or when it does not need prior authorization at all
(AD-PA-NOT-REQUIRED). Each request has its lines, its money at risk (sum of p_cut x amount over flagged lines), its risk
(`high` = a red line or a line more likely cut than not, `mid` = flagged, `skip` = does not need approval) and its issues:

| source | when | kind | precision shown |
|---|---|---|---|
| rule | a soft or hard rule fired (info rules are notes, not issues), or the PA-not-required rule | from the rule id, else its family | the rule's measured precision on the tenant's history, or "not measured yet" |
| check | the line's value is far above the usual (`outlier`, new column of the lines file) | price | - |
| model | a flagged line that nothing above explains | the first actionable factor that raises the risk (no diagnosis, no complaint, price, duplicate), else the reason family | the model's alert precision on months it never saw (`metrics.valid.policy.precision`, 74% today) |

Kinds: documentation, price, duplicate, no_pa, data, review. The reason shown is the explanation's first sentence that
is not the chance of a cut (the request header shows it). Filters: kind, risk, search (request, service, code, payer,
issue code), only open. A person marks each issue **done** or **not a problem** with a reason code (already documented,
payer accepts, intended, data wrong, other; never free text, so no patient detail is stored) in `worklist_marks`
(alembic 0012); a request is corrected when every issue is marked. The marks are kept with the rule or model that
raised the issue, to measure it later (not used for training yet). Built requests are cached per lines file, language,
rule set and model version.

## Rules studio (`/admin/rules`, phase 1 API)

The tenant's rules by pack (official, payer, learned, custom) with status and measured precision; a rule's logic in plain
words (if / and / then, scope), its effect on history (precision, lift against the overall rate, lines, new lines it
adds and their precision, the verdict), the "try before you decide" table (alert share and precision now and as a
warning), by payer, the versions and the change log. Admins measure any version that is not retired (the page polls
until the background measurement ends), approve, activate, pause, retire, edit (a new version once measured) and create
rules with the builder: field from the readable fields, operator, typed value (lists for in / not in, numbers when
numeric), messages in both languages, payers and dates. Operators read only.

## Payers and thresholds (`/admin/payers`)

The knowledge base's payer settings: the prior-authorization threshold (SAR), filing and resubmission windows (days).
The threshold is what makes "does not need prior authorization" possible; without it no request is ever called that.
Other settings of a payer are kept as they are on save. A sandbox tenant refuses (409 `sandbox_tenant`).

## Live console (`/prior-auth/live`; API keys moved to `/admin/users`)

The request and Teriaq's answer side by side, with three sample cases (documented lab tests, MRI with no complaint,
OPD consultation under a threshold) that fill the request; every answer comes from the real API. Status, server and
round-trip time, a coloured answer per line with its next steps, the raw JSON, the same call as `curl`, and the keys
(admins) below.

## Insights (`/insights`)

Every chart is a filter, and the filters live in the URL (`payer`, `from_month`, `to_month`, `reason`, `department`,
`service`, `category`), so a view can be shared:

* the month bars set the month (the trend itself always keeps every month, so another month is one click away);
* the reason bars set the reason: "denied for this reason" over every line, so rates keep their denominator (a reason is
  a question about all lines, not a subset; `outcomes/intelligence.apply_filters`);
* "where the money is lost" (`breakdowns`): per payer, department, service or category, the groups of at least 20 lines
  (smaller ones are counted, never shown) by money lost, with their denial rate and top reason; a row sets that filter;
* an opportunity's "show these lines" sets its group and reason;
* active filters are chips (remove one, or clear all);
* the denied lines of the view (`GET /v1/outcomes/lines`, most money first, 25 a page): request, service, payer,
  department, reason and codes, outcome, approved later, and whether the Auditor would have flagged it. The payer's
  free-text remark is never sent.

Checked on a 32,500-line slice of the SGH answers in a separate local tenant: 22% of lines denied (3.83 M SAR), medical
necessity 46% of the loss; with the reason filter the rate becomes that reason's 11% and the opportunities appear
(TAWUNIYA medical necessity 17% against 11%, about 285 k SAR at the average rate).

## Checked

Headless Chrome against the dev API (port 8010, tenant demo) in English and Arabic: Today, the correction list, the
rules studio, payers, the console. Fixed on the way: the chance of a cut repeated as the reason of model issues, names
like "E. N. T." breaking the right-to-left order (now isolated), a cut-off search hint, measuring offered only on
drafts (any version but a retired one can be measured).

## Booking a demo and demo keys (2026-10-24)

There is no open demo. A visitor who wants to see Teriaq books the free diagnosis session (no person's name or title
on the site since 2026-10-27, docs/booking.md), and only then gets a private demo key.

* `/book` (BookPage): the session (online, its length, with Teriaq's team, synthetic data, then a demo key), the fee
  said once on the card when there is one ("Only $50 to book"), the steps, and the booking form on the page itself
  (BookingWidget, 2026-10-27: pick a time from the owner's Google Calendar, details, PayPal, then Confirm, which works only once the payment is
  approved). Its own small service runs it (`rcm.booking`, docs/booking.md). Cal.com was dropped: it no longer
  charges through PayPal. A fee of 0 makes the page say "No booking fee" and drop the payment step.
* The site's "I have a demo key" opens the demo server's sign-in with the key field open (`/login?key=1`): demo keys
  work only there. The site build takes its address from `VITE_DEMO_URL`; the landing page lives on the demo server
  itself, so `make demo-deploy` passes `/app`. Unset, it is the platform's own sign-in.
* Every "Sign in" on the site goes to `/signin` (SignInPage, 2026-10-27): it checks the platform's server answers
  (a no-cors fetch of `<APP_URL>/favicon.svg`, 5 s) and then replaces the page with the platform's sign-in (keeping
  `next`, or the admin door with `?to=admin`); when the platform is stopped it says "The platform is for subscribers.
  To try Teriaq, book a demo first" with Book a demo, I have a demo key, and Try again. Never a browser error page.
* After the meeting the owner makes a key at `/owner/demos` (name, organization, e-mail, days 1-60). The key
  (`tq_demo_...`) is shown once; the database keeps its HMAC. On `/login` "I have a demo key" opens a field; the key
  signs in to `RCM_DEMO_TENANT` as an operator named after the person, for one shift at most and never past the key's
  expiry. Keys can be revoked; uses and last use are listed.
* Every "try" button now points to `/book`: the header (visitors), the home hero and closing band, the service
  introductions, the sign-in page and the footer.

## Service introductions (2026-10-24)

A visitor does not know the services yet, so the header's services menu, the home cards and the footer lead to
`/services/<slug>` (recovery, prior-auth, claims, documentation, insights): the service's name, tagline and
description, an illustration, what you get, and the other services. Signed in, the same links open the service.
