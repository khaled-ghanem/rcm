# Security

The controls in the code today: sign-in, sessions, two-step sign-in, hospital SSO, network ranges,
invitations, support sessions, authorization, encryption, logging and privacy workflows. Roles, subscriptions
and branches are described in [ARCHITECTURE.md](ARCHITECTURE.md), servers and backups in
[OPERATIONS.md](OPERATIONS.md).

These are code controls, not certifications. Do not claim compliance, Saudi hosting, monitoring or tested
restores beyond what [OPERATIONS.md](OPERATIONS.md) shows.

## Principles

- Every authenticated data operation checks tenant, branch, subscription, service role and deployment profile.
  A caller's `tenant_id` field is never authorization (403 `forbidden` when it differs).
- Secrets stay out of Git, output, bundles and logs. Clinical text is encrypted at rest. Patient ids become
  per-tenant HMACs.
- Real patient data lives only in its own Kingdom-hosted deployment after a data processing agreement; dev and
  demo hold synthetic data only.
- Prefer an audited administration flow for routine changes. Emergency production access needs a recorded
  reason, minimal scope and follow-up.

## Sign-in

- Passwords: stdlib scrypt (N=2^14, r=8, p=1, 16-byte salt; the cost is stored in the hash), constant-time
  verification, at least 10 characters. An unknown name still costs one hash (`src/rcm/platform/accounts.py`).
- Doors: `POST /v1/auth/login {username, password, console: app|admin}`. The admin door admits only managers
  (admin, branch_admin; 403 `not_admin`). A wrong name or password both answer 401 `invalid_credentials`.
- The owner is an admin of `RCM_PLATFORM_TENANT` signed in through the admin door; `require_owner` checks
  tenant, role and console (403 `not_owner`).
- Rate limits: 8 failed tries per name and 40 per address in 5 minutes (successes never count); refresh 60
  failures per address; MFA 5 wrong codes per account; demo keys share the address limiter.
- Accounts from the command line: `python -m rcm.platform.accounts create|password|mfa-reset --username ...`
  (asks for the password; audited).

## Two-step sign-in

- TOTP (RFC 6238: HMAC-SHA1, 6 digits, 30 s, one step of drift), each code accepted once. The 160-bit secret
  is sealed with a key derived from `RCM_HASH_SECRET`; 10 recovery codes are stored as HMACs
  (`src/rcm/admin/mfa.py`).
- `RCM_MFA_REQUIRED` (alias `REQUIRE_MFA`) is on by default only with `RCM_ENV=prod`. The organization policy
  is `admins` (default), `all` or `optional`, set by the owner (`PUT /v1/owner/tenants/{id}/mfa`). Required
  means role admin, or everyone under `all`.
- A correct password answers a 5-minute ticket that is never a session (401 `mfa_ticket`). Errors: 401
  `invalid_code`, 409 `mfa_required`, 409 `mfa_self`. Resets go through another admin, the owner or the CLI.
- Routes: `/v1/auth/mfa`, `/v1/auth/mfa/setup`, `/activate`; `/v1/me/mfa[...]`; `PUT /v1/admin/settings/mfa`;
  `POST /v1/admin/users/{id}/mfa/reset`; `POST /v1/owner/tenants/{id}/users/{aid}/mfa/reset`.

## Sessions

- The session is an HS256 JWT (`RCM_JWT_SECRET`) lasting `RCM_SESSION_MINUTES` (720) with a `session_stamp`
  (password fingerprint). Every call re-reads the account: inactive, tenant or role changed, or a new password
  answers 401 `session_ended`. In prod a token without a stamp or an account also ends.
- Every sign-in sets an HttpOnly, SameSite=Lax refresh cookie on path `/v1/auth`, Secure on https or in prod,
  living `RCM_REFRESH_DAYS` (30) after last use. It rotates on each use with 60 s of grace; reuse after that
  ends the grant. A refresh is checked like a sign-in (active, password, network, SSO, newly required MFA).
- "Trust this browser" (`RCM_TRUSTED_DEVICE_DAYS`, 30; 0 = off) skips the code step. The cookie is per account
  and tied to the password and MFA secret fingerprints.
- Cookie names carry a prefix: `tq` on `suite`, `tq_<profile>` elsewhere (for example `tq_recovery_refresh`).
  Grants live in `auth_grants` as HMACs only (`src/rcm/api/grants.py`).
- `POST /v1/auth/refresh`, `POST /v1/auth/logout`, `DELETE /v1/me/sessions` (sign out everywhere), `DELETE
  /v1/me/trusted-browsers`. Demo and support sessions are never renewed.

## Hospital sign-in (SSO)

- OpenID Connect with providers `entra`, `google` or `oidc` (`src/rcm/admin/sso.py`): server-side code flow
  with PKCE S256, a one-time `state` (10 minutes) bound to a cookie, and a nonce. ID tokens must be RS256 or
  ES256 with issuer, audience and time checks; Entra checks `tid`, Google `hd` and `email_verified`. The email
  domain must be the organization's. The client secret is sealed with the hash secret.
- The redirect is `<origin of RCM_APP_URL>/v1/auth/sso/callback`: set `RCM_APP_URL` on every server.
- When enforced, staff cannot use a password (403 `sso_required`); admins keep password plus two-step.
- Routes: `GET/PUT/DELETE /v1/admin/sso`, `PUT /v1/owner/tenants/{id}/sso`, `POST /v1/auth/sso/start`, `GET
  /v1/auth/sso/callback`. Tables `sso_connections`, `sso_logins`.

## Network ranges

- Per organization the mode is `off` (default), `monitor` or `enforce`, with CIDR ranges per branch
  (`src/rcm/admin/network.py`). A person may come from their branches' ranges, an API key from its branch's.
- Monitor writes `network_would_block` to the audit log (at most hourly per person and address); enforce
  answers 403 `network_blocked`. The policy is cached 60 s.
- Anti-lockout: an admin's save that would refuse their own address answers 409 `network_lockout`.
  Break-glass: the owner's `PUT /v1/owner/tenants/{id}/network` skips that check. The platform tenant, support
  sessions and demo sessions are never network-checked.
- The client address comes from uvicorn's proxy headers. The suite nginx and Control's Cloudflare proxy
  overwrite `X-Forwarded-For`; the product template's nginx passes it through, so the outer proxy must
  overwrite it.

## Invitations

- People join by invitation, never by a password someone else chose. Token `tq_inv_` + random, stored as an
  HMAC, valid 7 days, single use (409 `invitation_used`). The inviter sets role, services, service roles and
  branches; the invitee picks a user name and password (`src/rcm/admin/invites.py`).
- The owner invites a new organization's first admin. Routes: `/v1/admin/invitations`,
  `/v1/owner/tenants/{id}/invitations`, `GET/POST /v1/auth/invitations/{token}`.

## Support sessions

- Teriaq's owner may act in an organization's admin console only while the organization allows it
  (`config_json.support.allowed`, optional end date; else 403 `support_not_allowed`), with a reason, for 15 to
  120 minutes (`src/rcm/admin/support.py`).
- The token is an admin JWT `support:<id>`; an ended session answers 401 `support_ended` within 15 s.
- Scope: `/v1/me`, models, reference options, names review, mapping, codes and `/v1/admin/*` only (403
  `support_scope` elsewhere). Even there it cannot create API keys, delete member history, change support,
  MFA, recovery or SSO settings, change the subscription, reset MFA, or touch workspace ownership or privacy.
  Each change is audited as `support_change`.

## Authorization chain

`current_user` (`src/rcm/platform/identity.py`) decodes the JWT or API key, re-checks the account, applies the
support scope or the network check, then `enforce`:

1. The route's services intersected with the deployment's (403 `service_unavailable`).
2. The tenant's subscription (403 `service_not_subscribed` or `subscription_suspended`, 402
   `subscription_read_only` or `subscription_expired`).
3. The person's assigned services (403 `service_not_assigned`) and role level (403 `service_role`).
4. In privacy-enforced deployments, a recorded processing agreement before clinical writes (403
   `privacy_policy_required`); DELETE of claims under a retention hold answers 409 `privacy_retention_hold`.

Keys and demo sessions skip the person checks but not the tenant checks. Branch scope answers 403 `site_scope`
or `branch_scope`, 422 `site_required`, and 404 for another branch's object. Recovery adds the desk check (403
`desk_role`) and optional four eyes (409 `four_eyes`). Every list and lookup is filtered by the caller's
tenant: API tests check that another organization gets 404, and `tests/api/test_route_sweep.py` calls every
route as an outsider and fails on any 500 or an error outside the standard shape.

## Encryption and hashing

- `RCM_DATA_KEY` holds comma-separated Fernet keys: the first encrypts, all decrypt (rotation).
  `EncryptedJSON` stores `{"enc": token}`; a missing or wrong key raises `MissingKey`, answered 503 `data_key`
  (`src/rcm/db/crypto.py`).
- Prod refuses claim uploads and doctor links without the key; idempotent replays, privacy exports and backups
  need it too. Batch files are encrypted through `src/rcm/batch/storage.py`.
- HMAC-SHA256 with `RCM_HASH_SECRET`: patient and member ids (claims use `<secret>:<tenant>`, member history
  `<secret>:<tenant>:member`), API keys, invitations, demo keys (`tq_demo_`), doctor-link tokens and PINs, and
  session grants. Losing the hash secret breaks patient linkage and keys; keep a protected copy.
- Doctor links: token plus a 6-digit PIN, both HMACs, 72 hours, 5 tries, one answer, every step audited.
- Prediction stores hashes, flags and probabilities, never raw clinical inputs; batch outputs omit raw patient
  fields; the member history keeps only (HMAC member, service, date, HMAC request) for
  `RCM_MEMBER_HISTORY_DAYS` (120).
- Clinical text (dictations, papers, remarks, claim notes) reaches an external model provider (`anthropic`,
  `gemini`) only for the synthetic demo tenant (`RCM_DEMO_TENANT`) or when `RCM_ALLOW_EXTERNAL_LLM_CLINICAL`
  is set (off by default). Every external client asks `src/rcm/platform/clinical_text.py` before each request,
  with the tenant set by the caller; a refusal sends nothing, the caller takes its template, and the log
  carries the reason code only. The local model is always allowed.

## HTTP headers and limits

- Product API responses: nosniff, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`,
  COOP same-origin, a Permissions-Policy that denies camera, geolocation, microphone and payment, CSP
  `default-src 'none'; frame-ancestors 'none'` (except `/docs`), `Cache-Control: no-store`, and HSTS in prod
  over https. Every response carries `X-Request-ID` and `X-Response-Time-Ms`.
- Control (`src/rcm/platform/http.py`) sets the same CSP with `Referrer-Policy: no-referrer`.
- nginx adds nosniff and DENY to web pages; the web pages have no CSP yet.
- JSON bodies over 1 MB answer 413 `payload_too_large`; multipart uploads are limited by their routes. Zipped
  uploads (.xlsx, .docx) that unpack to far more than they weigh are refused (`src/rcm/data/archive.py`).
- Model answers are read through `json_text` (Markdown fences stripped) and shape-checked; outside text in a
  prompt is marked as material, never as instructions.

## Logging and audit

- Request logs record method, route template (or `<unmatched>`), status, duration and request id; errors log
  exception type names only. Uvicorn runs with `--no-access-log` and nginx with `access_log off`, so
  doctor-link tokens and claim references never appear in logged URLs.
- Errors always have the shape `{"error": {"code", "message", "details"}}`.
- `audit_log` holds tenant, user, action, object type and id, address and a JSON detail (never patient data).
  Owner acts are written as `teriaq:<user>`. Views: `/v1/admin/audit`, `/v1/owner/audit`,
  `/v1/owner/tenants/{id}/audit`. Control keeps its own `control_audit`.

## Privacy workflows

- Single-service production deployments (prod, any profile but `suite` or `control`, or `RCM_PRIVACY_ENFORCE`)
  need a recorded `organization_data_policies` row before clinical processing (403 `privacy_policy_required`);
  training needs a separate authorization (403 `training_not_authorized`).
- Requests (`/v1/privacy/requests`): identity verified first, approved by a different admin (403
  `privacy_four_eyes`), exports expire after 24 hours (410). Completion is blocked by coverage gaps (409
  `privacy_coverage`) and by retained older backups (409 `privacy_backups_pending`). These routes stay
  available after a subscription ends.

## Workspace ownership

`workspace_owners`: the owner must be transferred to another active admin of the same organization before
being demoted or disabled (409 `workspace_owner`); another admin cannot reset the owner's credentials (409
`workspace_owner_credentials`). A transfer needs the current password, the workspace id and a code.

## Production guards

- Prod refuses default or empty `RCM_JWT_SECRET` and `RCM_HASH_SECRET`, hides `/docs` and `/openapi.json`
  (always hidden in Control), and has no `POST /v1/dev/token`.
- Environment files for products and Control come from `docker/products/init_env.py` (mode 0600, refuses to
  overwrite, prints only the path).
- Never print `.env`, tokens, keys or patient data, in code, logs, commits or tool output.

## Accepted risks

Cloudflare terminates TLS in front of every host, so it sees an API key once, in Control's answer when the key
is issued, and every entitlement snapshot (organizations, terms, key hashes, never keys). A signed snapshot
can be replayed for up to 300 s, which can hold back a revocation by that long. A deployment checks its
freshness at most every 10 s, so failing closed may lag by that much.

Control's server actions (docs/DECISIONS.md, 2026-11-11): whoever holds the owner's Control sign-in can start,
stop, back up, reset and redeploy the main server, with no second check per action (the owner's choice; a
two-step confirmation can be added). Control's role `teriaq-control-ec2` (docker/iam/README.md) may describe
every instance in the account, start and stop the main server, run the one document `teriaq-server-action` on
it, read the results of any Run Command, and do what `AmazonSSMManagedInstanceCore` allows a managed instance
(among others, read parameters in Parameter Store). It has no IAM, S3 or terminate right. A deploy runs a
release tag as root on the main server: whoever can push a `v*` tag to GitHub decides the code that runs
there.

Deploying a service (step C.5): its secrets are made on the main server and never leave it. Control sends only
a one-time enrollment code through SSM (random, kept by Control as an HMAC, single use, 15 minutes, never
logged or audited); it shows in SSM's command history until it is used or expires, and is worth nothing after.
The server exchanges it over HTTPS for the deployment's agent key, which never passes through AWS. The
enrollment route needs no sign-in, is rate limited per address and answers every refusal alike. Control's
Cloudflare token (`RCM_CONTROL_CLOUDFLARE_TOKEN`, a secret in Control's env file) is meant to hold only
"Cloudflare Tunnel: Edit" on the account and "DNS: Edit" on the zone: with it, whoever holds Control's server
or its secrets can change any tunnel's routes in the account (Control's own included) and any DNS record of
teriaqhealth.com, so it can send any hostname anywhere. Control itself only adds and removes the five
services' hostnames and keeps every other route.

Purging an organization (step C.6): the deployment deletes every row of the tenant in every table its database
holds and the tenant's files, and Control keeps a receipt of counts, never a row. Backups are not edited: the
encrypted backups made before the purge hold the organization until they age out (`RCM_BACKUP_KEEP_DAYS`, 14
days) and the server's copies until 14 newer copies replace them; the receipt names each, and a restore of one
brings the organization back. A purge is irreversible on the live data, needs the owner's sign-in, the
organization's name typed again and a reason, and is refused for the demo and platform tenants and under a
retention hold. The restore drill runs the copy in a container with no network and no published port, and
reports counts only.

## Open gaps

Tenant isolation is enforced by the application (no Postgres row-level security); web pages have no CSP; the
six acceptance checks before real data (cross-tenant keys, the Recovery flow, prediction failures, a restore
drill, monitoring, a release security review) are outstanding. The full list is in [BACKLOG.md](BACKLOG.md).

## Demo trial spaces

A demo key may open a private trial space for the prospect's own test files (owner decision, 2026-11-12). Its
uploads are kept, encrypted, for the owner to download; every other tenant's uploads are still deleted after
processing. The space is its own tenant: other keys and the shared demo never see it, and no external model
provider reads it. The page tells the prospect to use test files only, never patient data; the owner relies on
that promise, since the demo server is outside the Kingdom. Downloads are audited without content, and the space
is purged 30 days after its key ends.
