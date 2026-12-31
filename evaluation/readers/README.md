# Reading test

Both readers read the 30 demo invoices, and every value is compared with `evaluation/demo/answers.json`.

| | Reader A | Reader B |
|---|---|---|
| What it is | PaddleOCR-VL 1.8, a vision-language model that copies the page | The text inside a digital PDF, or PP-OCRv6 small, which recognises characters line by line |
| Runs in | llama.cpp's server, on the same computer | Python, on the processor |
| Download | 1.8 GB | None beyond the Python packages |

Both then use the same label rules in `workers/readers/fields.py`, so they are only partly independent.

## Result, 30 December 2026

Eight critical fields: both tax IDs, number, date, amount before tax, VAT, stamp duty and total.

| | Reader A | Reader B | B on page images only |
|---|---|---|---|
| Invoices with every critical field right | 28 of 30 | 27 of 30 | 27 of 30 |
| Critical fields left empty | 9 of 240 | 10 of 240 | 10 of 240 |
| **Critical fields wrong** | **0** | **0** | **0** |
| Other fields wrong | 6 | 0 | 0 |

**Together:** on 27 invoices, both readers agree on all eight critical fields and are right. They never agree on a wrong
value. A person must look at three:

| Invoice | Why |
|---|---|
| 11, smudged total | Both read `1.39,500`. That is not a valid amount, so the total stays empty |
| 12, photo | Reader B cannot read the buyer's tax ID. Reader A can |
| 30, blurred photo | Nothing usable. Reader A invents text here, and none of it was accepted as a field |

What reader A gets wrong:

- **Supplier names** on five invoices: a lost accent (`Electro`) or capitals (`COURRIER`). Identify a supplier by tax ID, not by name.
- **One description:** `Bouilloirs` instead of `Bouilloires`.
- **Small commas:** on a whole page it can turn `1,000` into `1000`. It now reads such a number again, enlarged, and accepts it only
  if the digits are identical. Without this step, stamp duty stayed empty on several invoices.

**Decision:** keep both readers. Neither is too weak to build on.

## What this does not show

- It is not an accuracy figure. The pages are invented, clean and in four layouts, and the label rules were adjusted on these same
  pages. Real invoices will have other layouts, stamps, handwriting and Arabic.
- Arabic is not scored. The only Arabic here is a slogan under some supplier names, and reader A copied it exactly on 2 invoices of 5, reader B on none.

## Speed on the demo laptop, 31 December 2026

Windows 11, Ryzen 7 4800H, 16 GB of memory, GTX 1650 Ti with 4 GB, plugged in.

| | PDF | Scan | Photo |
|---|---|---|---|
| Reader A | 9.9 s | 10.2 s | 10.8 s |
| Reader B | 0.0 s | 1.5 s | 1.7 s |

One after the other, that is about 12 seconds for a new scan or photo. This covers the two readers only, not the whole application.
In the application, reader A uses the graphics card only if you [turn it on](../../README.md#use-the-graphics-card).
Reader A used at most 2.1 GB of graphics memory. On a 4-core server without a graphics card, it took 20 to 65 seconds a page.

## Measure the speed on the demo laptop

These steps are for Windows PowerShell, and worked on the laptop above. You need [uv](https://docs.astral.sh/uv/), 3 GB of free
disk, and an up-to-date graphics driver.

1. Install llama.cpp, which can use the graphics card, then close and reopen PowerShell:

   ```
   winget install --id ggml.llamacpp --exact
   ```

2. Download the two model files, once, one after the other. At 400 KB/s this takes over an hour:

   ```
   curl.exe -L --create-dirs -o models/reader-a.gguf https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8-GGUF/resolve/160d75aebaf1c56c6bd3b8b195e14d2a2b9b52a2/PaddleOCR-VL-1.8-GGUF.gguf
   curl.exe -L -o models/reader-a-eyes.gguf https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8-GGUF/resolve/160d75aebaf1c56c6bd3b8b195e14d2a2b9b52a2/PaddleOCR-VL-1.8-GGUF-mmproj.gguf
   Get-FileHash models/*.gguf
   ```

   The hashes must start with `01583C92C074` and `7562BDDA1150`.

3. Start reader A and leave this window open. `--special` is required: without it, the places on the page are missing.

   ```
   llama-server --model models/reader-a.gguf --mmproj models/reader-a-eyes.gguf --host 127.0.0.1 --port 8118 --ctx-size 16384 --parallel 1 --n-gpu-layers 99 --special
   ```

4. In a second window, in this folder:

   ```
   uv run --group readers python -m evaluation.readers.speed
   ```

   Only the first run after starting the server shows the real speed. The server remembers pages it has read, so later runs take about
   4 seconds a page.

## Run the test again

`readings/` holds what each reader saw, so scoring needs no model. To score, run `uv run python -m evaluation.readers.report`.
To read the invoices again, see the commands at the top of `run.py`. If you change `fields.py`, only the scoring has to run again.
