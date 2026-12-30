# AccountantAI

A platform that helps accountants in Tunisia handle more companies, at the same accuracy. AI reads and suggests.
Exact rules calculate. A person approves every entry and signs every month.

**Status:** demo in progress, milestone 3 of 8 (reading test). Use invented data only. Never load a real
client document into this version.

## Run it on your computer

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/), started.

1. Copy `.env.example` to a new file named `.env`.
2. In `.env`, set `DEMO_PASSWORD` to a password of your choice, 12 characters or more.
3. In this folder, run:

   ```
   docker compose up --build
   ```

4. Open <http://localhost:3000>. The first start takes a few minutes.

| Demo user | Sees |
|---|---|
| `responsable@demo.example` | All three demo companies |
| `assistant@demo.example` | One company only |

Both use your `DEMO_PASSWORD`. After five wrong passwords, a user must wait 15 minutes.

To stop, press Ctrl+C. To erase the demo database and start again, run `docker compose down --volumes`.
Do this too if you change a database password in `.env` after the first start.

## Folders

| Folder | Contents |
|---|---|
| `web/` | Screens, in French (Next.js) |
| `api/` | Sign-in, sessions and company access (FastAPI) |
| `core/` | Money rules, with no access to network or database |
| `db/` | Database definition, in numbered files, and the demo users |
| `workers/readers/` | The two invoice readers |
| `evaluation/` | 30 invented invoices, their correct answers, and the [reading test](evaluation/readers/README.md) |
| `deploy/` | Docker files |
| `tests/` | Automated tests |

The other workers and the LLM gateway arrive in later milestones.

## The demo invoices

`evaluation/demo/files` holds 30 invented purchase invoices for the three demo companies: digital PDFs, scans and phone
photos. 18 are clean and 12 contain a planted situation. [The list](evaluation/demo/README.md) says what must happen to each.

## Run the tests

With the application running, [uv](https://docs.astral.sh/uv/) installed, and the default `ADMIN_DB_PASSWORD`:

```
export TEST_ADMIN_URL=postgresql://postgres:local-demo-admin@127.0.0.1:5433/postgres
uv run pytest
```

In Windows PowerShell, write the first line as `$env:TEST_ADMIN_URL = "postgresql://..."`.
The tests create their own databases and delete them, so your demo data is not touched.

## Rules for changing the database

- Never edit a file in `db/migrations` that has already run. Add a new numbered file. The start-up step refuses edited files.
- A table that holds client data must filter its rows by firm and company. A test fails if one does not.
- The API and the workers have separate logins. Neither may do anything until it takes a role, and a worker cannot take
  a person's role. Never give the workers the API's password.
