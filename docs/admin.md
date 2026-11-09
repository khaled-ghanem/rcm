# Administration: Teriaq's owner console and each hospital's admin console

Decided with the owner on 2026-10-27, after a review of how multi-tenant B2B (and healthcare) platforms separate the
platform operator from the customer's administrator (sources at the end).

Who sees what (subscriptions per service and branch, the price book, branch admins, roles per service, four eyes):
[access_model.md](access_model.md).

## Principles

1. **Two planes, two kinds of administrator.** The *owner console* (`/owner`, Teriaq only) is the control plane:
   hospitals, their branches, subscriptions, onboarding, models, support access, the platform's audit. Each
   hospital's *admin console* (`/admin`) is that hospital's own administration: its people, branches, keys, payers,
   rules and its audit. The two are never the same screen, and the owner's own tenant is not a hospital.
2. **The owner does not hold hospitals' passwords.** Hospital admins and staff join through one-time invitation
   links and set their own password. (Later: MFA, then the hospital's own sign-in through SSO.)
3. **Support access, not shared accounts.** To act inside a hospital's console the owner opens a *support session*:
   only while the hospital allows it (its admin turns it on), for a stated reason, for at most two hours, shown to
   the hospital, every change written to the hospital's audit log. A support session reaches the administration
   only, never the services' patient-level data (minimum necessary).
4. **Hospital, then branches, then people.** A hospital (the tenant, FHIR *Organization*) has branches (FHIR
   *Location*: name, city, time zone, network ranges). People and API keys may be limited to branches.
5. **Network ranges are an extra lock, not the login.** Off by default; per hospital: *monitor* (record what would
   be refused) before *enforce*; never saved if it would lock out the admin saving it; the owner can always turn it
   off (break-glass). The visitor's address is taken only from our own proxy, never from what a client writes.
6. **Every administrative act is audited**, and a hospital sees its own audit log (support sessions included).
7. **Patient data stays minimal and encrypted.** History files uploaded to train a hospital's model are encrypted
   at rest, used for that hospital only, and deleted after training; the owner console shows aggregates, not rows.

## Structure

```
Teriaq platform (owner, RCM_PLATFORM_TENANT; owner console /owner)
 └─ Hospital = tenant = subscription holder (admin console /admin)
     ├─ Branches (sites): name, city, time zone, network ranges (CIDR)
     ├─ People: role (viewer | operator | admin) + services + branches; joined by invitation
     ├─ API keys: role + optional branch (its ranges apply)
     ├─ Settings: network mode (off | monitor | enforce), support access (allowed, until)
     ├─ Model: the general one or its own (history uploads -> training -> comparison -> promote / roll back)
     └─ Audit log
```

## Phase 1 (2026-10-27)

| Part | Owner console | Hospital admin console |
|---|---|---|
| Hospitals | list, create (with an invitation for the first admin), subscription per service | - |
| Branches & network | view, edit, turn network checks off (break-glass) | add / edit branches and ranges, monitor / enforce (anti-lockout) |
| People | the hospital's admins, invite or resend | invite people (role, services, branches), change, deactivate |
| Support access | open a session (reason, minutes) when allowed; end it | allow / stop allowing; see and end sessions |
| Model | upload history on the hospital's behalf, train, compare, promote / roll back | upload history, see the comparison |
| Audit | per hospital, and the platform's own | the hospital's own |

Phase 2: two-step sign-in (TOTP). Phase 3: the hospital's own sign-in (OpenID Connect) and each branch's data. Both
built on 2026-10-27 (below).

### Built (2026-10-27)

- Server: `rcm/admin/` (network.py, support.py, invites.py, training.py), `api/admin_routes.py` (hospital admin +
  the public invitation routes), new owner routes in `api/owner_routes.py`, tables `sites`, `invitations`,
  `support_sessions`, `training_runs` + columns `user_accounts.sites`, `api_keys.site_id`, `audit_log.detail`
  (alembic 0019, `session.ADDED_COLUMNS`). Tests: `tests/api/test_admin_routes.py`.
- Web: `/owner` (hospitals, demo keys, activity) and `/owner/hospitals/:id` (tabs subscription, branches & network,
  admins, model, support, activity); `/admin/security` and `/admin/activity` in each hospital's console; `/invite/:token`
  (join) and `/support` (the tab a support session opens in). Components in `app/components/admin/AdminPanels.tsx`.
  Tests: `web/src/test/admin.test.tsx`.
- The owner's acts are written to a hospital's log as `teriaq:<user>`, so the hospital always sees them as Teriaq's.
- A support session never touches the hospital's data: the services' routes, dictation samples, the upload centre
  and the history files (upload or delete) are refused by the server and hidden in the console; it cannot make API
  keys, delete the member history or grant itself access. Signing out of it ends it.
- Training a hospital's model runs `ml/train_tenant.py` inside the API container (one at a time, `nice 10`); the image
  and `IMAGE_ML` carry it with `ml/configs/costs.yaml`. A large history needs memory (about 3 GB for 1.8 M lines):
  check the server's size before training a big file there.

## Phase 2: two-step sign-in (built 2026-10-27)

- `rcm/admin/mfa.py`: TOTP (RFC 6238; HMAC-SHA1, 6 digits, 30 s, checked against the RFC's test vectors), 160-bit
  secret sealed with a key from `RCM_HASH_SECRET`, one step of drift either side, a code accepted once (the last step
  is stored), ten single-use recovery codes kept as HMACs. Routes in `api/mfa_routes.py`; columns
  `user_accounts.mfa_*` (alembic 0020).
- Who: every administrator (Teriaq's owner included) at their next sign-in; a hospital may require it of everyone
  (`/admin/security`, policy `admins | all`). Since 2026-11-02 the server switch is `REQUIRE_MFA` (see Sessions).
- Sign-in: a right password answers a five-minute ticket (`mfa: verify | enroll`) instead of a session; the ticket is
  never a session, dies when the password changes, and only completes its own step; five wrong codes in five minutes
  wait. Setting up shows a QR code (segno, SVG data address) and the key as text, then the recovery codes once.
- Own account: `/account` (and `/admin/account`, `/owner/account`): turn on, new recovery codes, turn off (only when
  not required, and only with a code from the app). A lost phone: another administrator resets it
  (`/admin/users`), the owner resets a hospital's admin (`/owner/hospitals/:id`, admins tab), the owner's own account
  from the command line (`python -m rcm.api.accounts mfa-reset --username ...`). Every step is audited; a support
  session can neither reset nor change the policy.

## Sessions: staying signed in and trusted browsers (built 2026-11-02)

The second step at every sign-in slowed the daily work down. Three changes keep it safe without asking again and again
(`rcm/api/grants.py`, table `auth_grants`, alembic 0025):

- **Who must use it.** `REQUIRE_MFA` (also `RCM_MFA_REQUIRED`) is on by default only with `RCM_ENV=prod`; the demo
  server sets `REQUIRE_MFA=0`, development is off unless set. Teriaq's owner may make it `optional` for one
  organization (`PUT /v1/owner/tenants/{id}/mfa`, policy `admins | all | optional`); a hospital admin can only pick
  `admins` or `all`. Anyone who turned it on themselves is always asked for the code (except on a trusted browser).
- **Trusted browser.** The code step has "Trust this browser for N days" (`RCM_TRUSTED_DEVICE_DAYS`, 30; 0 = never
  offered), ticked by default with a warning for shared computers. The browser gets an HttpOnly, SameSite=Lax cookie
  (`tq_dev_<account hash>`, path `/v1/auth`, Secure in prod) holding a random token kept only as an HMAC; the password
  alone signs that person in there until it ends. A new password, a reset or re-made second step, a deactivated account,
  or "Ask for the code everywhere again" on `/account` (`DELETE /v1/me/trusted-browsers`) ends it. One cookie per
  account, so a shared workstation keeps each person's own; a cookie of one account never opens another.
- **Staying signed in.** Every sign-in (password, code, SSO) also sets a refresh cookie (`tq_refresh`, HttpOnly,
  SameSite=Lax, path `/v1/auth`), valid `RCM_REFRESH_DAYS` (30) after its last use. When the 12-hour session
  (`RCM_SESSION_MINUTES`, 720) ends, the web app calls `POST /v1/auth/refresh` once (calls failing together share it)
  and retries; on opening the app with an ended session it renews before showing the sign-in page. Each refresh
  replaces the token; the one before works for 60 seconds (two tabs), after that showing it ends the grant (it was
  copied). A refresh is checked like a sign-in: active account, same password, the branch's network, SSO enforcement,
  a newly required second step; the role and console follow the account as it is now. `POST /v1/auth/logout` ends it
  on sign-out; `DELETE /v1/me/sessions` ("Sign out of every browser" on `/account`) ends them all. Demo keys and support
  sessions are never renewed (a demo sign-in clears any refresh cookie left in the browser).

## Phase 3: the hospital's own sign-in and each branch's data (built 2026-10-27)

- Sign-in with the hospital's accounts (`rcm/admin/sso.py`, `api/sso_routes.py`, tables `sso_connections`,
  `sso_logins`, alembic 0021): Microsoft Entra ID, Google Workspace or any OpenID provider. Authorization code with
  PKCE from the server, a one-time state bound to the browser by a cookie, nonce, the ID token's signature against the
  provider's keys (RS256/ES256), issuer, audience, expiry; Entra's `tid`, Google's `hd` + `email_verified`; the
  e-mail's domain must be the hospital's (each domain belongs to one hospital). The person is the account with that
  e-mail, or a pending invitation to it, or (when allowed) a new account with the chosen role. The hospital may require
  it of its staff; administrators keep password + two-step sign-in so an outage at the provider never locks them out;
  the owner can stop requiring it or switch it off. The redirect address to register is
  `<origin of RCM_APP_URL>/v1/auth/sso/callback`, so `RCM_APP_URL` must be set on every server (e.g.
  `https://<host>/app`).
- Each branch's data (`rcm/admin/branches.py`, `batches.site_id`, `claims.site_id`, alembic 0022): files of requests,
  answer files and claims belong to the branch they were uploaded for; Insights and the recovery queue follow. A person
  limited to branches sees and uploads only those (one branch: automatic; several: they choose); an administrator sees
  the whole hospital and can look at one branch. Another branch's file or claim answers 404. In the app the branch is
  a workspace setting (the header's switcher, remembered per hospital; the upload page shows where a file goes).
  Approvals and coverage stay hospital-wide (they are the member's).

### How the owner uses it

1. `/owner` -> "New hospital": name, code, the first admin's e-mail, services and dates. The admin gets a one-time
   link (e-mailed when SES is set, else shown once to copy) and chooses their own user name and password.
2. The hospital's admin adds branches and their public address ranges, tries *monitor*, then *enforce*; invites
   staff with their services and branches; allows support access when they want help.
3. From the hospital's page the owner sees the subscription, branches, admins, model and activity; opens a support
   session (reason + minutes) while it is allowed; uploads a history and trains, then serves the model only when it
   beat the general one.

## Law and hosting (for the contracts, not code)

Under Saudi PDPL Teriaq processes patient data for the hospital: a data-processing agreement, minimum access,
breach notice to the authority within 72 hours. NCA's cloud controls (CCC-2:2024) apply to cloud services; hospitals
often ask for hosting in the Kingdom or the GCC. The platform is per region (docs/platform.md), so a Saudi copy runs
in-region.

## Sources

- Platform vs tenant administration, control plane vs data plane: WorkOS, "How to design an RBAC model for multi-tenant
  SaaS"; LoginRadius, "Access control for B2B multi-tenant platforms"; Frontegg, "RBAC best practices".
- Support access and impersonation: SSOJet, "Critical audit log events for B2B SaaS"; Accountable, "HIPAA for SaaS".
- Organization and location: HL7 FHIR R4 *Location* and *Organization*.
- Network allowlists: tenant allowlist designs with monitor mode and anti-lockout (open-source issues and PRs);
  Cloudflare, "Zero trust for SaaS"; the X-Forwarded-For spoofing pitfall.
- Saudi rules: PDPL and NCA CCC guides (azizme.com, grcvantage.com, saudicomplianceinstitute.com).
- Two-step sign-in: RFC 6238 (TOTP) and RFC 4226; NIST SP 800-63B-4 (throttling, replay, recovery); OWASP MFA cheat
  sheet; vendors' recovery-code practice (ten single-use codes, shown once).
- The hospital's sign-in: OpenID Connect Core 1.0 and Discovery; RFC 7636 (PKCE); Microsoft identity platform docs
  (v2.0 endpoints, tenant-scoped issuer, `tid`); Google's OpenID Connect reference (`hd`, `email_verified`, "the
  e-mail's domain alone does not prove the account is managed").
