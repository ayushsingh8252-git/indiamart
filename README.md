# LeadLocker

Helps IndiaMART sellers reply to every lead and chase every quote and payment on WhatsApp.

**Status: Phase 0 (scaffold).** The apps run and talk to each other. There are no product features yet.

## Run it

You need Docker with Compose, and Python 3 to generate the secrets.

1. Create `.env` with fresh secrets. This does nothing if `.env` already exists.

   ```sh
   python scripts/make_env.py
   ```

2. Start everything:

   ```sh
   docker compose up --build -d
   ```

3. Open http://localhost:3000. The API health check is at http://localhost:8000/health.

If a port is taken, change `WEB_PORT` or `API_PORT` in `.env` and start again.

Changing `POSTGRES_PASSWORD` after the first start does not change the password of the existing database.
Keep a safe copy of `FERNET_KEY`: without it, saved WhatsApp tokens cannot be read.

## Containers

| Name | What it does |
|---|---|
| `web` | Next.js pages |
| `api` | FastAPI. Applies database migrations when it starts |
| `worker` | Background jobs (arq) |
| `postgres` | Data |
| `redis` | Job queue, saved to disk |

Only `web` and `api` are reachable from the host, and only on localhost.

## Common commands

```sh
docker compose exec api pytest                                 # tests; needs the worker running
docker compose logs -f api worker                              # logs
docker compose exec api alembic current                        # database version
```

To add a migration, run this in `backend/`, then edit the new file:

```sh
uv run alembic revision -m "describe the change"
```

Rebuild with `docker compose up --build -d` after any code change.

On a server, set `BUILD_TARGET=prod` in `.env` to leave out the tests and test tools.

## Where things are

- `backend/app/`: API and worker
- `backend/migrations/`: database changes
- `frontend/app/`, `frontend/components/`: pages and components
- `frontend/i18n/`: all user-facing text, English and Hindi. The build fails if Hindi is missing a key
- `DECISIONS.md`: choices made where the spec was unclear, wrong or in conflict
- `BACKLOG.md`: ideas not being built now
