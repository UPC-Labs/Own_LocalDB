# 02 - Import and export (MySQL, PostgreSQL, SQLite, MongoDB, CSV, JSON)

*Module M2.*

**In plain words:** move your data in and out. Export a database so MySQL, PostgreSQL, SQLite or MongoDB can open it, or bring in a CSV, JSON or SQL file.

**Setup:** [00-install.md](00-install.md).

## Use it

Console commands (or the **Output** panel of the web app):

```
export mydb as backup in sqlite      -> Downloads\<you>\backup.sql   (sqlite3 new.db < backup.sql)
export mydb as backup in mysql       -> Downloads\<you>\backup.sql   (mysql -u USER -p DB < backup.sql)
export mydb as backup in postgres    -> Downloads\<you>\backup.sql   (psql -d DB -f backup.sql)
export mydb as backup in mongo       -> Downloads\<you>\backup.js    (mongosh "mongodb://localhost/DB" backup.js)
export mydb as backup in csv         -> backup.csv       export mydb as backup in json  -> backup.json
import backup.sql   |   import backup.json   |   import backup.csv        (every table in the file)
import people.csv into students                                          (one table, name of your choice)
```

In the web app, **Export SQL** (left rail) shows `CREATE TABLE` text for PostgreSQL, MySQL or SQLite, and has an **Export with data** button. See [14-workbench.md](14-workbench.md).

* Exports include rules (primary key, unique, not null, defaults) and indexes.
* Import looks in the project folder first, then in your `Downloads\<you>\` folder. It never overwrites an existing table, and a file with any bad row imports nothing. In CSV an empty cell means NULL.

## Test it

```powershell
python -m pytest tests/exporters tests/importers -q
```

Expected: **47 passed**.

Manual: in the console `create database t; use t; make a (id INT PRIMARY KEY, name TEXT); include a (id, name) values (1,'x'); export t as t_backup in sqlite;`. Expected: the file `Downloads\<you>\t_backup.sql` exists. With `sqlite3` installed: `sqlite3 check.db < Downloads\<you>\t_backup.sql` then `select * from a;` shows the row.

## Limits

Importing a `.sql` file does not read rules yet (they are exported, not imported). For messy files with spelling problems use [10-smart-import.md](10-smart-import.md).
