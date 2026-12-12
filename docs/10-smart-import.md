# 10 - Smart Import and Clean (AI)

*Module M11.*

**In plain words:** drop in a messy CSV or JSON file. The AI suggests clean table and column names; plain code tidies the data. You see the whole plan before anything is saved.

**Setup:** [00-install.md](00-install.md) with Ollama (optional: without it, safe default names are used and the import still works).

## Use it

Web app: **Smart import** (upload icon in the left rail) -> drop the file -> **Preview** -> check -> **Import now**.

Console: put the file in the project folder (or your `Downloads\<you>` folder), then
```
smartimport messy_people.csv
smartimport messy_people.csv into people
```
and type `yes` or `no`.

What the plan shows: table name, columns with types and a short meaning, and every cleaning step with counts and examples.

Cleaning is plain code: extra spaces trimmed, `NA`/`null`/`-` become empty, `Rs. 1,200` becomes 1200, `chennai` and `Chennai ` merge into one spelling, exact duplicate rows are left out, phone-like and `007` values stay text. An `id` primary key is added if none exists.

Privacy: sample values go to the AI only if it runs on your computer (Ollama) or `XDB_AI_SHARE_DATA=yes`.

## Test it

```powershell
python -m pytest tests/ai/test_smartimport.py tests/server/test_smart_import_api.py -q
```

Expected: **22 passed**.

Manual: save this as `messy.csv`:
```
Full Name,City,Amount
 Asha ,chennai,"Rs. 1,200"
Ravi,Chennai,300
Ravi,Chennai,300
```
In the web app: open any database, **Smart import**, choose the file, **Preview**. Expected: columns like `full_name`, `city`, `amount` (INT), a note that 1 duplicate row is dropped and `chennai` is merged with `Chennai`. **Import now** -> the table opens with 2 rows.

## Limits

Files up to 5 MB. The AI only suggests names; if its answer is wrong, a safe default plan is used.
