# 07 - Search by meaning, chat with your data, data checks

*Module M8.*

**In plain words:** find rows by what they *mean* ("beach near Chennai" finds "Marina shoreline"), ask questions in words and get answers from your real data, and let the database point out suspicious data (duplicates, typos like `Chennai` vs `chennai`, odd numbers).

**Setup:** [00-install.md](00-install.md) with Ollama and the `nomic-embed-text` model (the installer downloads it). Without it, search falls back to a built-in word matcher (typos and partial words only) and tells you so.

## Use it

```
semantic index places about                     build the search index for a text column (re-run after adding rows)
semantic search places about for beach near chennai limit 5
semantic status        semantic drop places about
chat which city has the most users?             AI writes one read-only query, we run it, you get an answer
check users            (or just: check)         finds outliers, duplicates, empty columns, spelling variants. No AI used.
```

* The index is stored beside the database (`yourdb.vectors`), never inside it. SQL tables need a primary key.
* `chat` sees only the schema. The sentence answer is written only when the AI runs on your computer. The query is always shown.
* API: `GET /api/db/{db}/tables/{t}/search?column=about&q=beach&limit=5`, `POST .../semantic-index {"column":"about"}`.
* The newer **chat with memory and charts** in the web app is in [12-chat-memory-charts.md](12-chat-memory-charts.md).

## Test it

```powershell
python -m pytest tests/ai/test_semantic.py tests/ai/test_check_and_chat.py -q
```

Expected: **40 passed**.

Manual: console: `make places (id INT PRIMARY KEY, name TEXT, about TEXT); include places (id, name, about) values (1,'Marina','a long sandy beach in Chennai'),(2,'Fort','old stone fort with cannons'); semantic index places about; semantic search places about for seaside`. Expected: Marina first. Then `check places;`. Expected: hints, or "nothing suspicious".

## Limits

The built-in fallback matches words, not meaning. Edited rows are matched on old text until you re-index.
