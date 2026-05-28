# QueryGuard AI Prototype

Phase 1 CLI prototype for reviewing SQL, PostgreSQL, and NoSQL-style query requests against schema/design files.

## What It Does

1. Reads schema/design files from `input/`
2. Lets the user choose one file in the CLI
3. Lets the user write a query live
4. For SQL/PostgreSQL, tries to run `EXPLAIN (FORMAT JSON)` in a local Docker PostgreSQL sandbox
5. Sends schema + query + planner result to Ollama model `gemma4:31b-cloud`
6. Saves a Markdown report as `queryguard_report.md`
7. Falls back to simple local analysis if Docker or Ollama is unavailable

## Folder Structure

```text
QueryGuardAIPrototype/
  input/
    01_sql_light_schema.sql
    02_sql_standard_schema.sql
    03_sql_advanced_schema.sql
    04_postgresql_light_schema.sql
    05_postgresql_standard_schema.sql
    06_postgresql_advanced_schema.sql
    07_nosql_light_schema.json
    08_nosql_standard_schema.json
    09_nosql_advanced_schema.json
  queryguard_cli.py
  queryguard_report.md
```

## Run

```powershell
cd C:\Users\jaisn\Desktop\playground\QueryGuardAIPrototype
python .\queryguard_cli.py
```

## Docker Setup

The CLI expects Docker Desktop to be installed and running. Docker Desktop is installed on this machine, but if the CLI says the daemon is unavailable, open Docker Desktop once and wait until it says the engine is running.

When Docker is available, the CLI will automatically create/start a PostgreSQL sandbox container:

```powershell
docker run --name queryguard-postgres -e POSTGRES_PASSWORD=secret -p 55432:5432 -d postgres:alpine
```

You do not need to run that command manually unless you want to test Docker yourself. The CLI tries to manage it.

The CLI also searches for Docker at the standard Windows Docker Desktop path:

```text
C:\Program Files\Docker\Docker\resources\bin\docker.exe
```

## Ollama Setup

If you want the LLM report path, make sure Ollama is running and the model is available:

```powershell
ollama run gemma4:31b-cloud
```

If Ollama is unavailable, the CLI still writes a fallback report using simple local rules.

## Important Safety Notes

The LLM does not directly connect to any database. The application code collects safe context and sends it to the model.

For Phase 1, the Docker database is a sandbox, not the user's real database. It loads schema only, runs PostgreSQL `EXPLAIN (FORMAT JSON)`, and rolls back the temporary schema.

The CLI only attempts Docker planner analysis for SQL/PostgreSQL and only for `SELECT` or `WITH` queries. It blocks mutation-style statements in planner mode.

NoSQL files are currently analyzed through schema context and LLM/static review. A real MongoDB container and `explain()` path can be added later.

## Example PostgreSQL Query

```sql
SELECT * FROM products
WHERE name LIKE '%shirt%'
ORDER BY created_at DESC;
```

## Example Advanced PostgreSQL Query

```sql
SELECT *
FROM transactions
WHERE merchant_name LIKE '%coffee%'
ORDER BY created_at DESC;
```

## Example NoSQL Query

```javascript
db.products.find({
  name: /shirt/i
}).sort({ created_at: -1 }).limit(20)
```

End query input with:

```text
END
```

## Product Mindset

QueryGuard should behave like a tool a real developer uses before merging database-related code. It should not only say "this query is slow." It should explain why, show what the planner found, suggest an optimized query, and recommend schema/index changes when the current schema cannot support the requested search pattern efficiently.
