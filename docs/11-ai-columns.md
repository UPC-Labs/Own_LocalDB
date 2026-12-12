# 11 - AI columns

*Module M12.*

**In plain words:** add a **new column** that the AI fills in for every row by reading other columns, for example `mood` (happy, angry, neutral) from a `review` text, or a Tamil translation.

**Setup:** [00-install.md](00-install.md) with Ollama (row text goes to the AI, so it works only with Ollama on your computer, or with `XDB_AI_SHARE_DATA=yes`).

## Use it

Web app: **AI column** (left rail, or the button on a table) -> pick the table, name the new column, tick the columns the AI should read, describe the task, choose the answer type (text, number or labels) -> **Preview 3 rows** -> **Fill all rows** (progress bar and **Stop**).

Console:
```
aicolumn reviews mood using text as happy|angry|neutral: is this review happy, angry or neutral?
aicolumn places about_ta using about: translate into Tamil
aicolumn products score using description as number: rate from 1 to 10 how premium this sounds
```
You see 3 sample answers first. `yes` fills every row, `no` cancels.

Safe by design: everything is computed first and saved in **one** step. Stopping, an AI failure, more than 30% unusable answers, or someone editing the table meanwhile leaves the table exactly as it was. Existing columns are never changed. Answers are checked (one of your labels, a number, or text up to 200 characters) and are never run as commands. Limit: 500 rows per run (`XDB_AI_COLUMN_MAX_ROWS`), 5 columns to read. A CPU laptop needs a few seconds per different input.

## Test it

```powershell
python -m pytest tests/ai/test_aicolumn.py tests/server/test_ai_column_api.py -q
```

Expected: **35 passed**.

Manual: make a table `reviews (id INT PRIMARY KEY, text TEXT)` with 3 rows ("I love it", "Terrible, broke in a day", "It is okay"). **AI column** -> new column `mood`, read `text`, answer type labels `happy | angry | neutral`, **Preview 3 rows**. Expected: three sensible labels. **Fill all rows**. Expected: the table gains a `mood` column.

## Limits

A 3B model can mislabel. Always read the 3 samples before you press Fill.
