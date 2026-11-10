# Teriaq: the make commands

Run them from this folder (`rcm`). `make` alone, or `make help`, prints this table.
Where Teriaq runs: on this laptop (`local*`), on the dev server (`server-*`: the subscribers' platform at `/app/`), on
the demo server (`demo-*`: always on, the public face: the landing page at `/` with its booking, and the demo platform
with synthetic data at `/app/`), or on both servers at once (`cloud-*`).

## Everything at once

| Command | What it does |
|---|---|
| `make local` | Everything on this laptop: the API (:8010), the platform (:5173) and the site (:5175). Ctrl+C stops all three |
| `make cloud-start` | Starts both servers (dev and demo), waits for them, then prints their public links |
| `make cloud-stop` | Stops both servers. Nothing is lost; the public links stop until the next start |
| `make cloud-status` | The state and address of both servers |
| `make cloud-deploy` | Sends the current code to both servers and rebuilds them, one after the other, each after a copy of its database |
| `make cloud-backup` | Copies both servers' databases now (`~/teriaq-backups` on each server, newest 14 kept) |
| `make cloud-links` | The public links of both servers |

## On this laptop, one part at a time

| Command | What it does |
|---|---|
| `make local-api` | The API alone on :8010 |
| `make local-app` | The platform (the services) alone on :5173; needs the API running |
| `make local-site` | The marketing site alone on :5175 |
| `make local-stop` | Frees this project's ports (8010, 5173, 5175) when something was left running; never touches port 8000 |
| `make local-worker` | The queue worker (only with RCM_BATCH_MODE=queue) |
| `make local-docker` | The whole stack in Docker: API :8001, site + platform :8082 (platform at /app/), Postgres :5433 |
| `make local-docker-stop` | Stops the Docker stack |
| `make local-demo-data` | Replaces the local `sandbox` tenant with the demo's synthetic world (and its two sample files when the API runs) |
| `make local-llm-key` | Sets the external model in the local .env: asks for gemini or anthropic and the key (the key is not shown) |
| `make local-booking-google` | Connects your Google Calendar to the site's booking once: opens Google's consent page and saves the token in .env (not shown). docs/OPERATIONS.md, "Booking service (the landing site)" |

## The dev server (`server-*`) and the demo server (`demo-*`)

Every command exists for both: write `server-` for the dev server or `demo-` for the demo server.

| Command | What it does |
|---|---|
| `make server-start` / `make demo-start` | Starts the server and waits until it answers; the services start by themselves |
| `make server-stop` / `make demo-stop` | Stops the server (its disk and data stay) |
| `make server-status` / `make demo-status` | State, address and type |
| `make server-deploy` / `make demo-deploy` | Sends the current code and web build, copies the database(s) (`docker/backup_db.sh`), then rebuilds the services there: the platform (dev), the landing page + booking + demo platform (demo). `make deploy` = `server-deploy` |
| `make server-backup` / `make demo-backup` | A consistent copy of the server's SQLite database (the demo: also the booking database) in `~/teriaq-backups` on that server |
| `make server-logs` / `make demo-logs` | Follows the services' logs; `SVC=api` for one service; Ctrl+C to stop following |
| `make server-restart` / `make demo-restart` | Restarts the services; `SVC=api` for one |
| `make server-ssh` / `make demo-ssh` | A shell on the server; `CMD="docker ps"` runs one command |
| `make server-tunnel` / `make demo-tunnel` | Opens the server's web on this laptop through SSH: localhost:9090 (dev) / localhost:9091 (demo) |
| `make server-public` / `make demo-public` | Turns on the public HTTPS link (Tailscale Funnel); the first time it prints a sign-in link to open |
| `make server-link` / `make demo-link` | Prints the public link |
| `make server-llm-key` / `make demo-llm-key` | Sets the external model on the server (gemini free tier or anthropic): asks here, the key hidden, sent over SSH |
| `make demo-booking-keys` | Sends the booking settings (Google, PayPal, hours, fee) from this laptop's .env to the demo server and restarts its booking service |
| `make server` | `server-start` then `server-tunnel` |
| `make demo-reset` | Puts the demo back to its first state now: a fresh synthetic world and the two sample files (it also runs every night) |

## Building and checking the code

| Command | What it does |
|---|---|
| `make setup` | Installs the Python package and the development tools |
| `make hooks` | Once per clone: installs the pre-push hook that refuses direct pushes to main |
| `make test` | The whole Python suite, in parallel (about 4 minutes; 9 without -n auto) |
| `make test-fast` | The Python tests without those marked slow (the inner loop) |
| `make test-api` | Only the API tests (tests/api) |
| `make lint` / `make typecheck` | ruff / mypy |
| `cd web && npm test` | The web tests |
| `make clean-data` | Cleans the raw export (data/raw) into data/processed |
| `make train` / `make evaluate` / `make tune` | Trains the prediction models / the hold-out report / tuning |
| `make world` | The claims world from the cleaned export (WORLD_ARGS="--claims 20000 --no-db") |
| `make mine-rules` | Measures the rules and writes the candidates |
| `make backup REMOTE=...` | Copies the repository to a private Git remote |

## Good to know

* The dev server costs about USD 2.5 a day while it runs, the demo server about USD 0.6. Stop what you are not using
  with `make cloud-stop` (or one of them with `server-stop` / `demo-stop`).
* Keep the demo server on: it is the public face. The landing page, its booking (its own small `booking` container)
  and the demo all live there, so stopping the dev server never takes them down. Set the booking up once with
  docs/OPERATIONS.md, "Booking service (the landing site)".
* Public links: the landing page + demo at https://teriaqhealth.com, the subscribers' platform at
  https://app.teriaqhealth.com/app. Both are set in the Makefile (`SITE_LINK`, `APP_LINK`).
* SSH is allowed only from your current internet address (security group `teriaq-dev-ssh`). If `server-*` says SSH
  does not answer after your address changed, update that rule.
* Model keys never go in chat, git or the command line: the `*-llm-key` commands ask for them hidden and write them into
  the right .env (mode 600). Gemini's free tier is for the demo's synthetic data only, never for real patients.
