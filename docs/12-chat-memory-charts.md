# 12 - Chat with memory and charts

*Module M13.*

**In plain words:** ask your database questions like talking to a person, and ask follow-ups. Results come back as a table, a one-sentence answer, and, when it makes sense, a bar, line or pie chart.

**Setup:** [00-install.md](00-install.md) with Ollama.

## Use it

Web app: open the AI panel (**Ask AI**, top right) -> **Chat**.
```
how many people per city?
now only above 25                 (follow-up: it remembers the last 6 questions)
show that as a pie chart          (bar, line or pie; drawn automatically for "label + number" results)
draw the ER diagram               (opens the diagram)
```
Console: `chat <question>` and `chat reset`.

* The AI sees the schema and your earlier questions and queries, **never result rows**, and writes one read-only query. We run it, so the numbers come from your database. **Query used** is always shown, with a button to open it in the query editor.
* The sentence answer is written only when the AI runs on your computer (or `XDB_AI_SHARE_DATA=yes`); tables and charts always work.
* Charts are drawn by plain code (2 to 30 rows, a label column and a number column).
* Memory is cleared after 2 hours idle, on **New chat**, or when you switch database. Chats are private to each person.
* API: `POST /api/db/{db}/chat {question, chat_id}`, `DELETE /api/db/{db}/chat/{chat_id}`. A read-only project key can chat.

## Test it

```powershell
python -m pytest tests/ai/test_converse.py tests/server/test_chat_api.py -q
```

Expected: **19 passed**.

Manual: with a `people (id, name, city)` table of a few rows, ask `how many people per city?`. Expected: a table, a bar chart, and a "Query used" section. Then `show that as a pie chart`. Expected: a pie chart.

## Limits

The model may pick the wrong table or column on vague questions: be specific. It cannot change data (chat is read-only).
