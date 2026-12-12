# 04 - AI assistant: ask, design, fix (plain English, Tamil, Tanglish)

*Module M6.*

**In plain words:** type what you want in your own words. The AI turns it into a database command and **shows you the plan first**. Nothing changes until you say `yes`.

**Setup:** [00-install.md](00-install.md) with Ollama and the `llama3.2:3b` model (the installer does this). Works offline on a CPU laptop. Online Claude is optional: set `ANTHROPIC_API_KEY`.

## Use it

In the console or the web app's **Do** tab (AI panel, right side):

```
ask show students with marks above 80            (also: kelu / kelvi)
design a college app with students, courses and marks
fix                                              (explains your last failed command and suggests a corrected one)
ai status                                        (which AI is connected)
yes / no                                         (Tanglish: aam, sari / venda, illai)
```

You always see a label: **READ-ONLY**, **CHANGES DATA** or **DELETES DATA**, plus "affects N of M rows". Several commands run together: if one fails, none are applied.

**Safety, in plain words**

* Only table and column **names and types** go to the AI, never your rows (`fix` sends the failed command text).
* Every suggestion is re-checked by our own parser and limited to safe commands (no `use`, `remove`, `import`, `export`) and to your role.
* Without an AI, typos still get "Did you mean ...?" hints.

## Test it

```powershell
python -m pytest tests/ai/test_assistant.py tests/server/test_assistant_fake.py -q
```

Expected: **80 passed** (uses a stand-in AI, so Ollama is not needed).

Manual (needs Ollama running):

1. Console: `create database t; use t; make students (id INT PRIMARY KEY, name TEXT, marks INT); include students (id, name, marks) values (1,'Ram',90),(2,'Sita',70);`
2. `ask show students with marks above 80`. Expected: a plan `select * from students where marks > 80`, labelled READ-ONLY. Type `yes`. Expected: Ram's row.
3. `design a library with books and members`. Expected: a plan with `make` commands. Type `no`. Expected: nothing created.
4. `selct * from students` then `fix`. Expected: an explanation and a corrected command.

## Limits

The 3B model is small: it can misread a request. That is why every plan is shown first. Slow on a CPU laptop (10 to 60 seconds).
