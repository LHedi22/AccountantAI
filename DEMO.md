# Demo guide

About 30 minutes, on one laptop, with invented invoices only. All file paths start from `evaluation/demo/files/`.

## The day before

1. Start the application as in the [README](README.md). The first start downloads about 7 GB: about five hours at 400 KB/s, so do it earlier.
2. Sign in as `responsable@demo.example`. In each company, drop all its invoices **except the three that are sent live**:

   | Company | Drop now | Keep for the demo |
   |---|---|---|
   | Comptoir Démo Négoce | `02` to `12`, without `04` | `01.pdf`, `04.jpg` |
   | Démo Services Conseil | `13` to `22` | |
   | Café Démo | `23` to `30`, without `28` | `28.pdf` |

3. Wait until nothing is "En lecture" on the board. This took 33 minutes on a 4-core computer without a graphics card.
   It is much faster with [the graphics card](README.md#use-the-graphics-card).
4. Compare the results with [the list](evaluation/demo/README.md).
5. In Café Démo, approve the six ready invoices and reject `30.jpg` ("Illisible"). December can then be signed during the demo.
6. Save this state:

   ```
   docker compose run --rm demo save
   ```

7. Go through the seven steps below once, then put everything back. Do this after every rehearsal:

   ```
   docker compose run --rm demo reset
   ```

   It takes a few seconds, reads nothing again, and keeps you signed in. Reload the page in the browser afterwards.

## On the day

Plug the laptop in, turn off sleep, open `deploy/reader-a-gpu.cmd`, start the application, run `reset`, and sign in. Have the backup video ready.

| Step | Do | Point to |
|---|---|---|
| 1. Board | Send `01.pdf` in Comptoir first, because it is read while you talk. Then open the board | One accountant, three companies, one month |
| 2. Clean invoice | Open `01.pdf`, choose a field, then approve | The place on the page lights up. Nothing is posted before he approves |
| 3. VAT error | Show the file `07.pdf` itself first, and ask him to find the error. Then open it in the platform | 330 instead of 380. There is no button to approve it |
| 4. Not sure | Open `10.jpg` ("Divers"), then `19.pdf` in Services | The account is empty: the platform does not guess |
| 5. Correction | Open `03.pdf`, change account 624 to 607, keep "Toujours utiliser ce compte" ticked, check and approve. Send `04.jpg` | `04.jpg` arrives with 607, and says that it follows his instruction |
| 6. Signature | Café Démo, "Fin de mois", December. Compare the three drawn invoices and sign. Then send `28.pdf` and approve it | The screen warns first. The new entry cancels the signature |
| 7. His turn | He processes the ten invoices of Démo Services Conseil alone. Stay silent and note where he hesitates | |

In step 7, `19` needs a supplier name and an account, `20` and `22` should be rejected, and the other seven can be approved.

Each invoice sent live takes as long as the laptop needs to read one page. Measure this at the rehearsal. If it is over two minutes,
show the video for that moment and continue.

## If something goes wrong

| Problem | Do |
|---|---|
| An invoice stays in "Lecture A" | Continue with another step and come back. If reader A has stopped, the invoice is held after about 90 seconds. The other reader's values are offered, and it can be completed by hand |
| The application must be restarted | `docker compose restart`. Nothing is lost, and you stay signed in |
| No internet | Nothing changes. Everything runs on the laptop, once it was started one time with internet |
| A step was done by mistake | `docker compose run --rm demo reset`, once no invoice is being read |
| The laptop fails | Show the video |

## Do not claim

- An accuracy percentage. These are clean, invented pages, and nothing was measured on real invoices.
- Hours saved, or a number of extra companies.
- Legal compliance. The tax rates come from published summaries, and no accountant has confirmed them.

## Ask him afterwards

1. Which step would you not trust, and why?
2. Which held invoices were unnecessary, and what did we fail to stop?
3. Are the accounts, the VAT and the withholding tax right for your clients?
4. What do you check before signing that the final page does not show?
5. Which accounting software do you use, and which import format does it accept?
6. Would you accept at most 1 wrong amount or tax ID in 1,000, and 1 wrong account in 100?
7. Can you share one past month from two clients, anonymised?

## Run the rehearsal automatically

With the application running, and Node.js 22 installed, a real browser can do all of the above. In `web/`, with `DEMO_PASSWORD` set as in `.env`:

```
npm ci
npx playwright install chromium
npm run rehearsal -- prepare                    # on an empty database: sends 27 invoices and compares them with the answers
docker compose run --rm demo save
npm run rehearsal -- demo --repeat-each 3       # the seven steps, three times. Each run starts with a reset
```

`DEMO_RECORD=1` also writes a video with captions in `web/test-results/`. Record a new one on the demo laptop.

## Rehearsed so far

On 30 December 2026, in Docker on a 4-core Linux server without a graphics card, with both real readers:

- The 27 prepared invoices all ended as listed, in 33 minutes.
- The seven steps ran three times in a row without a fault. One page took between 20 and 75 seconds.
- The LLM was replaced by fixed answers in those three runs. A further run without any LLM also passed: "Divers" and
  "Entretien clim bureau" are then held for a person to choose the account.
- On 31 December, the LLM that now runs on the computer itself answered "not sure" for "Divers" and maintenance
  (account 615) for "Entretien clim bureau", in Docker. The seven steps have not been repeated with it.
- With reader A stopped, an invoice was completed by hand. After a restart of every service, nothing was lost.

Not proven yet:

- Nothing has run on the demo laptop: Docker on Windows, the reading speed and the memory.
- The three runs were done by a script that never hesitates. Do at least one by hand.
