# Blank page after sign-in, 2026-11-06

## Confirmed cause

The subscriber nginx access log showed successful MFA verification and successful `/v1/me` and `/v1/me/sites` requests. It also showed requests for `/app/assets/SignedInRoutes-BLXFAJyD.js`, referenced by an older cached sign-in bundle. That deferred route file was absent from the current frontend directory. Nginx returned the SPA's HTML entry point with HTTP 200 and `text/html` for the missing `.js` URL. The browser could not import the signed-in routes and the application had no error boundary.

The older asset existed in the server's retained `dev-c922b91` rollback snapshot. Prior deployment commands removed old frontend files with `rsync --delete`; an already open or cached sign-in page could still need them. The November 6 UI publication retained the files present at that time, but did not recover chunks removed by the earlier deployment.

The previous deployment verification checked signed-out pages and asset hashes, but missed sign-in from a cached older entry point.

## Recovery and prevention

- Recovered missing versioned assets from the existing rollback snapshots without replacing current entry HTML or touching database contents.
- Added a guarded `vite:preloadError` handler. A network/module load failure refreshes the page once while preserving the session. A repeated failure, offline state, unrelated runtime error, or unavailable browser storage does not cause a refresh loop.
- Added a localized application error boundary with reload and return-to-sign-in actions, so a route failure has a visible recovery screen.
- Configured nginx to return 404 and `no-store` for missing assets, rather than the SPA HTML fallback. Existing hashed assets can be cached; HTML is revalidated on each use.
- Updated both Makefile deployment paths to retain previous hashed assets and transfer entry HTML after the other frontend files.

The preload-event behavior and HTML caching guidance were checked against the installed Vite implementation and [Vite's load-error handling documentation](https://vite.dev/guide/build#load-error-handling).

## Validation

- 248 frontend tests passed in 29 files, including missing-module recovery, retry limiting, unavailable storage, offline behavior, and a rejected signed-in module caught by the error boundary.
- Platform and public-site production builds passed.
- Production-browser cache regression: a missing signed-in module returning HTML is simulated after password sign-in; one automatic refresh reopened the workspace with the session preserved and exactly one login call. A persistent missing module showed the Arabic recovery screen after one refresh, with no document overflow.
- The browser regression uses intercepted test-only sessions and responses. It does not bypass or change live MFA requirements.

## Published fix

Release `972fa7a174e7cd21f92fdbe069181267bddecbd0` was pushed to `teriaq/sessions-intake-2026-11` and built from a clean Git archive. It was published on 2026-11-06 to the demo at 14:52 Cairo time and to subscribers at 14:53 Cairo time.

- Both proxies passed isolated and live nginx configuration tests, followed by graceful worker reloads. API, booking, reset, model, notification, and web container IDs stayed unchanged. Both APIs stayed healthy and ready; 251 backend source/configuration files on each host matched the unchanged backend.
- The demo's 84 frontend files and subscribers' 44 frontend files matched the release. Public HTML and all nine demo/site plus six subscriber JavaScript/CSS bundles matched by SHA-256. Both public app endpoints, the public site, and booking configuration returned HTTP 200.
- Public HTML responses carry `no-cache, must-revalidate`. Probes for nonexistent assets returned HTTP 404 with `Cache-Control: no-store` on both hosts and both demo asset prefixes.
- The cache-failure browser regression also passed on both public domains with intercepted test-only sessions: one missing signed-in module recovered after exactly one reload and one login call; persistent failure showed the recovery screen after one reload. Sessions were preserved, with no document overflow.
- Previous frontend trees and nginx configuration are retained under `~/teriaq-releases/demo-972fa7a174e7-signin/` and `~/teriaq-releases/dev-972fa7a174e7-signin/` for rollback.

A pre-fix tab can retain a failed module import, and the CDN can retain the old HTML error response at a legacy asset URL. An affected tab needs one hard refresh to load the new entry point and its new hashed chunks. No MFA policy or password changes are needed for this recovery.
