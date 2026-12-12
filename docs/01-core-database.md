# 01 - Core database: SQL mode, NoSQL mode, console, Tanglish

*Modules M1 to M4 and the Tanglish layer.*

**In plain words:** Own_LocalDB stores your data in files on your computer. You can use it like **SQL** (tables with fixed columns, like MySQL) or like **NoSQL** (flexible documents, like MongoDB). You type commands in a console, in English or in Tanglish. It protects your data: a crash never corrupts a file, and groups of changes can be all-or-nothing.

**Setup:** see [00-install.md](00-install.md). Start the app with `start.cmd`. The black window is the console.

## Use it

In the console (the black window), or in the **Output** panel of the web app:

```
create database shop;
use shop;
make users (id INT PRIMARY KEY AUTO_INCREMENT, name TEXT NOT NULL, email TEXT UNIQUE, city TEXT DEFAULT 'Chennai');
include users (name, email) values ('Ram', 'ram@x.com'), ('Priya', 'priya@x.com');
select * from users;
select city, count(*) as n from users group by city order by n desc;
update users set city = 'Salem' where id = 1;
delete from users where id = 2;
describe users;
index users (city);
explain select * from users where city = 'Salem';
begin; update users set city = 'Madurai'; rollback;
show tables;
exit
```

| Command | Meaning |
|---|---|
| `make` / `include` / `update` / `delete` | create table / add rows / change rows / remove rows |
| `select ... from ... where ... group by ... having ... order by ... limit ... offset ...` | read data. Joins: `inner join`, `left join`. |
| `index t (col)`, `unindex t (col)`, `show indexes t` | speed up searches |
| `begin`, `commit`, `rollback` | all-or-nothing groups (also in NoSQL mode) |
| `describe t`, `explain select ...` | see columns and rules / see whether an index is used |

**NoSQL mode:** choose **NoSQL** in the web app (or in the console menu). A collection is created with `make users`, documents are added with `include users {"name": "Asha", "age": 30}`, and the same `select` works.

**Tanglish:** every keyword has a Tanglish spelling, so `sei students (id INT, name TEXT)`, `serthu students (1, 'Ram')`, `kaattu * ingirunthu students enga id = 1` all work. English and Tanglish can be mixed. Spellings are in `xdb/parsing/tanglish.py`.

**Safety built in:** files are written to a temporary file and swapped in (no half-written database), `PRIMARY KEY`, `UNIQUE`, `NOT NULL` and `DEFAULT` are enforced, results follow SQLite's rules.

## Test it

Automatic (no AI, no internet needed):

```powershell
python -m pytest tests/parsing tests/engines tests/core/test_storage_safety.py tests/core/test_transactions.py -q
```

Expected: **194 passed**.

Manual (2 minutes):

1. Run the commands above. `select * from users;` should show Ram and Priya (Priya only until you delete her).
2. Run `include users (name, email) values ('Dup', 'ram@x.com');`. Expected: an error saying the email must be unique, and no row added.
3. Run `begin; delete from users; rollback; select * from users;`. Expected: your rows are still there.
4. Run `kaami tablegal;`. Expected: the same list as `show tables;`.

## Limits

No arithmetic in expressions (`marks + 5`), no subqueries, no RIGHT or FULL JOIN. Files are JSON, so this suits prototypes, college projects and small sites, not millions of rows.
