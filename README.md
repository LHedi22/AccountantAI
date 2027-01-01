# AccountantAI

A platform that helps accountants in Tunisia handle more companies, at the same accuracy. AI reads and suggests.
Exact rules calculate. A person approves every entry and signs every month.

**Status:** demo ready to rehearse on the demo laptop. The steps are in the [demo guide](DEMO.md). Use invented data only. Never load a real
client document into this version.

## Run it on your computer

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/), started, and a computer with 16 GB of memory.
Docker must be allowed to use 8 GB. On Windows, write this in the file `.wslconfig` in your user folder, then run `wsl --shutdown` and start Docker Desktop again:

```
[wsl2]
memory=8GB
```

1. Copy `.env.example` to a new file named `.env`.
2. In `.env`, set `DEMO_PASSWORD` to a password of your choice, 12 characters or more.
3. In this folder, run:

   ```
   docker compose up --build
   ```

4. Open <http://localhost:3000>. The first start downloads about 7 GB, including the 1.8 GB model of reader A
   and the 3 GB [LLM](#the-llm). No key is needed.

| Demo user | Sees |
|---|---|
| `responsable@demo.example` | All three demo companies |
| `assistant@demo.example` | One company only |

Both use your `DEMO_PASSWORD`. After five wrong passwords, a user must wait 15 minutes.

Open a company and drop invoices from `evaluation/demo/files/`. Each one is read twice and checked, then ends in one of three states:

| State | Meaning |
|---|---|
| Prête à revoir | Both readers agree and every check passed. The entry is suggested. A person must still review and approve it |
| À vérifier | At least one check failed. Every reason is shown, and a doubtful value is left empty |
| Doublon | The same invoice is already there |

"À revoir" lists what waits for you in every company: doubts first, then large amounts. See [reviewing an invoice](#reviewing-an-invoice).

Inside Docker, reader A runs on the processor and can take about a minute or more a page. The other steps take seconds. In the demo,
today is always 20 January 2027 (`DEMO_TODAY` in `compose.yaml`).

To stop, press Ctrl+C. To erase the demo database and the uploaded files, and start again, run `docker compose down --volumes`.
Do this too if you change a database password in `.env` after the first start. To go back to a prepared demo instead, see the [demo guide](DEMO.md).

## Reviewing an invoice

The page is on the left. The values, the suggested entry and the reasons are on the right. Choose a field to see its place on the page.
A field is empty when the two readers do not agree. Both readings are then shown under it, and you pick one or type the value.

| Key | Effect |
|---|---|
| `C` | Go to the first value to check |
| `Entrée`, in a field | Check the values. The entry is calculated again |
| `Échap` | Leave a field |
| `A`, then `Entrée` | Approve, and post the entry that is on screen |
| `R` | Reject, with a reason |
| `S` | Next invoice of this company |

- Typed values meet the same exact checks as read ones. Nobody can approve a total that does not add up, a VAT amount that does not match
  the dated rate, or an invoice for another company. If the invoice itself is wrong, reject it.
- A new supplier, an unusual amount and a cash payment over the limit need a confirmation by name.
- If you change the account, "Toujours utiliser ce compte" makes it the suggestion for this supplier's next invoices, after you approve.
- Rejecting an invoice brings its copies back to "À revoir". A rejection can be undone.
- An owner or senior can undo an approval with "Annuler l'approbation" and a reason. Nothing is erased: a mirror entry cancels the first
  one, the platform forgets what that approval taught it, and the invoice comes back to be corrected or rejected.

## Closing a month

Open a company, then "Fin de mois". The final page shows, for one month: invoices still open, doubts settled by a person, invoices set
aside, approvals undone, totals by account, and a random check.

1. Settle every open invoice. One without a certain date blocks every month, because it could belong to any of them.
2. Compare each drawn invoice with its entry: at least 3, or 1 in 10. The draw changes whenever a figure changes.
3. Sign, with your password again. Only an owner or senior can, once the month has ended.
4. Export. The CSV file holds only entries that were never exported, each with its own number, such as `ACH-2026-12-0001`.
   An earlier file can always be downloaded again, unchanged.

Any new entry in a signed month cancels the signature, and the month must be verified again. The database enforces this, not only the
screens. The column layout is a general one: the accounting software's own import format is not known yet. A text that
starts like a formula gets a leading `'`. Opened directly in Excel, a number such as `0633` loses its zero: import the column as text.

Recording that a month was filed with the tax office is not in the demo.

## The LLM

Most invoices need no LLM: the supplier's past purchases settle the account. For the others, such as "Entretien clim bureau" from a
supplier who sells and repairs, a small open model is asked what the expense is: [Qwen3.5 4B](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF) (Apache 2.0 licence).
It is free, needs no key or account, and runs in the `llm` service on this computer. That service has no way out to the internet,
so no text leaves the computer. If it does not answer, these invoices are held for a person and everything else works.

An answer counts only if three questions give the same one, the model gives it a probability of at least 95%, and it quotes the description.
Measured on 31 December 2026 on a 4-core server, on invented texts that no accountant has checked:

| Texts | Right | Not sure, so held | Wrong |
|---|---|---|---|
| 30 demo invoices | 13 | 17 | 0 |
| 129 descriptions used to adjust the question and the 95% limit | 120 | 9 | 0 |
| 45 descriptions written afterwards | 44 | 1 | 0 |

Before the 95% limit, 6 of the first 159 answers were wrong. No wrong answer in 204 texts does not prove that there will never be one,
so a person still approves every entry. In the demo, only invoices `10` ("Divers") and `18` ("Entretien clim bureau") need the LLM: the first is held, the second gets account 615.
One invoice takes 10 to 60 seconds. The model uses about 4 GB of memory, and gives it back after two quiet minutes.

To run the comparison again (about 25 minutes), start the model on its own, then ask it about every text:

```
docker build -f deploy/llm.Dockerfile -t llm deploy
docker run --rm -p 127.0.0.1:8119:8119 llm
uv run python -m evaluation.interpreter
```

## Use the graphics card

Optional, on Windows with an NVIDIA card of 4 GB. Reader A then takes about 10 seconds a page instead of a minute or more.
The LLM stays on the processor, because both do not fit on such a card.

1. Once: install llama.cpp and download the two model files, steps 1 and 2 of [these instructions](evaluation/readers/README.md#measure-the-speed-on-the-demo-laptop).
2. Each time: double-click `deploy/reader-a-gpu.cmd` and leave its window open. The application finds it by itself, within 10 seconds.

Close the window to go back to the processor. If it stops while a page is being read, that page is read again on the processor.
To see where each page went, run `docker compose logs reader-a`: port 8118 is the graphics card, 8120 the processor.
Pages still never leave this computer.

## Folders

| Folder | Contents |
|---|---|
| `web/` | Screens, in French (Next.js) |
| `api/` | Sign-in, sessions, company access, uploads, reviews and months (FastAPI) |
| `core/` | Money rules, checks of read and typed values, account table, suggested entry and export file, with no access to network or database |
| `storage/` | Uploaded files, in a local folder |
| `db/` | Database definition, in numbered files, and the demo users |
| `workers/intake/` | Opens a file and refuses an unreadable one |
| `workers/readers/` | The two invoice readers |
| `workers/llm_gateway/` | The only code that may use an LLM |
| `workers/workflow.py` | Takes each invoice from step to step |
| `evaluation/` | 30 invented invoices, their correct answers, and the [reading test](evaluation/readers/README.md) |
| `deploy/` | Docker files |
| `tests/` | Automated tests |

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

## How an invoice is processed

`open` (count pages, measure sharpness) → `read_a` and `read_b`, separately → `interpret`, only when needed → `check` ([the rules](core/invoice_checks.py)).

- The queue is the `workflow_job` table. A step saves its result and requests the next one in one transaction.
- A failed step is tried again after 5, 20 and 60 seconds. Then a person gets the invoice, with "Relancer la lecture" to start over.
- The account comes from the supplier's past purchases. If they went to several accounts, `interpret` asks the LLM for the nature of each
  line, three times. All answers must agree, be almost certain and quote the description, and [a table](core/natures.py) turns the nature into an account.
- Tax rates come from the `tax_rule` table, each with its dates and source. Without exactly one approved rate for the date, the invoice is held.
- A ready invoice gets a row in `proposal`: the entry, the withholding tax to expect, and every rule used. It is never the books.
- What a person changes goes in `review`, with the value before and after. Approval posts the last entry shown, in `journal_entry`.
- A signature in `sign_off` covers a fingerprint of the month (`period_snapshot`). If anything on the page changed since it was opened,
  signing is refused. Exported files are kept in `export_batch`.
- `open` also makes a picture of each page. The browser gets this picture, never the uploaded file.
- Limits: 10 MB a file, one page an invoice, PDF, JPEG or PNG.

These demo settings must be confirmed on real invoices: the sharpness limit in `workers/intake`, and in `core/invoice_checks.py`
the factor 3 for an unusual amount. An accountant must confirm the account codes and
every rate in `core/money_rules.py`, which come from published summaries.

## Rules for changing the database

- Never edit a file in `db/migrations` that has already run. Add a new numbered file. The start-up step refuses edited files.
- A table that holds client data must filter its rows by firm and company. A test fails if one does not.
- The API and the workers have separate logins. Neither may do anything until it takes a role, and a worker cannot take
  a person's role. Never give the workers the API's password.
