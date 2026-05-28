import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path


MODEL_NAME = "gemma4:31b-cloud"
OLLAMA_URL = "http://localhost:11434/api/chat"
INPUT_DIR = Path(__file__).parent / "input"
CONTAINER_NAME = "queryguard-postgres"
POSTGRES_IMAGE = "postgres:alpine"
POSTGRES_PORT = "55432"
WINDOWS_DOCKER_EXE = Path("C:/Program Files/Docker/Docker/resources/bin/docker.exe")
WINDOWS_DOCKER_BIN = str(WINDOWS_DOCKER_EXE.parent)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")


def list_input_files():
    INPUT_DIR.mkdir(exist_ok=True)
    return sorted([p for p in INPUT_DIR.iterdir() if p.is_file()])


def choose_file(files):
    print("\nFiles in input folder:")
    for idx, file in enumerate(files, start=1):
        print(f"  {idx}. {file.name}")

    while True:
        choice = input("\nChoose schema/context file number: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(files):
            return files[int(choice) - 1]
        print("Invalid choice. Try again.")


def infer_dialect(schema_file, schema_text):
    name = schema_file.name.lower()
    text = schema_text.lower()
    if "nosql" in name or "mongodb" in text or "collections" in text:
        return "nosql"
    if "postgres" in name or "bigserial" in text or "timestamptz" in text:
        return "postgresql"
    return "sql"


def choose_dialect(default_dialect):
    labels = {"postgresql": "postgresql / pqsql", "sql": "generic sql", "nosql": "nosql"}
    print("\nChoose query/database type:")
    print("  1. postgresql / pqsql")
    print("  2. generic sql")
    print("  3. nosql")
    default_num = {"postgresql": "1", "sql": "2", "nosql": "3"}[default_dialect]
    choice = input(f"Choice [{default_num} - {labels[default_dialect]}]: ").strip() or default_num
    return {"1": "postgresql", "2": "sql", "3": "nosql"}.get(choice, default_dialect)


def read_multiline_query():
    print("\nPaste/write your query. End with a line containing only END.")
    print("Example: SELECT * FROM products WHERE name LIKE '%shirt%';")
    lines = []
    while True:
        line = input("> ")
        if line.strip().upper() == "END":
            break
        lines.append(line)
    return "\n".join(lines).strip()


def run_command(args, input_text=None, timeout=60):
    env = None
    if WINDOWS_DOCKER_EXE.exists():
        env = dict(os.environ)
        env["PATH"] = WINDOWS_DOCKER_BIN + ";" + env.get("PATH", "")
    return subprocess.run(
        args,
        input=input_text,
        text=True,
        capture_output=True,
        timeout=timeout,
        env=env,
    )


def docker_command():
    docker = shutil.which("docker")
    if docker:
        return docker
    if WINDOWS_DOCKER_EXE.exists():
        return str(WINDOWS_DOCKER_EXE)
    return None


def docker_available():
    return docker_command() is not None


def ensure_postgres_container():
    if not docker_available():
        return False, "Docker CLI is not installed or not available in PATH."

    docker = docker_command()
    inspect = run_command([docker, "inspect", "-f", "{{.State.Running}}", CONTAINER_NAME], timeout=20)
    if inspect.returncode == 0 and inspect.stdout.strip() == "true":
        return wait_for_postgres()

    if inspect.returncode == 0:
        start = run_command([docker, "start", CONTAINER_NAME], timeout=60)
        if start.returncode != 0:
            return False, start.stderr.strip() or start.stdout.strip()
        return wait_for_postgres()

    run = run_command(
        [
            docker,
            "run",
            "--name",
            CONTAINER_NAME,
            "-e",
            "POSTGRES_PASSWORD=secret",
            "-p",
            f"{POSTGRES_PORT}:5432",
            "-d",
            POSTGRES_IMAGE,
        ],
        timeout=120,
    )
    if run.returncode != 0:
        return False, run.stderr.strip() or run.stdout.strip()
    return wait_for_postgres()


def wait_for_postgres():
    for _ in range(30):
        ready = run_command([docker_command(), "exec", CONTAINER_NAME, "pg_isready", "-U", "postgres"], timeout=10)
        if ready.returncode == 0:
            return True, "PostgreSQL sandbox is ready."
        time.sleep(1)
    return False, "PostgreSQL sandbox did not become ready in time."


def is_safe_planner_query(query):
    q = query.strip().lower()
    if not q:
        return False, "Empty query."
    if not (q.startswith("select") or q.startswith("with")):
        return False, "Docker planner mode only allows SELECT or WITH queries in Phase 1."
    blocked = ["insert ", "update ", "delete ", "drop ", "truncate ", "copy ", "create function", " do "]
    for token in blocked:
        if token in q:
            return False, f"Blocked unsafe token for Phase 1: {token.strip()}"
    return True, "safe"


def run_postgres_explain(schema_text, query):
    safe, reason = is_safe_planner_query(query)
    if not safe:
        return {"status": "skipped", "reason": reason}

    ok, message = ensure_postgres_container()
    if not ok:
        return {"status": "unavailable", "reason": message}

    sandbox = "sandbox_" + uuid.uuid4().hex[:10]
    script = f"""
\\set ON_ERROR_STOP on
BEGIN;
CREATE SCHEMA "{sandbox}";
SET search_path TO "{sandbox}";
{schema_text}
EXPLAIN (FORMAT JSON) {query};
ROLLBACK;
"""
    result = run_command(
        [docker_command(), "exec", "-i", CONTAINER_NAME, "psql", "-U", "postgres", "-d", "postgres", "-q", "-t", "-A"],
        input_text=script,
        timeout=90,
    )
    if result.returncode != 0:
        return {"status": "error", "reason": result.stderr.strip() or result.stdout.strip()}
    return {"status": "success", "plan": result.stdout.strip()}


def estimate_local_risks(query, dialect):
    q = query.lower()
    risks = []
    suggestions = []
    score = 85

    if "select *" in q:
        risks.append("Uses SELECT *, which may fetch unnecessary or sensitive columns.")
        suggestions.append("Select only the columns required by the feature.")
        score -= 12

    if re.search(r"like\s+['\"]%", q):
        risks.append("Leading wildcard LIKE search may prevent normal B-tree index usage.")
        suggestions.append("Use PostgreSQL trigram search, full-text search, or a normalized searchable column.")
        score -= 14

    if " where " not in q and any(word in q for word in ["select", "update", "delete"]):
        risks.append("Query has no WHERE clause; this can scan or modify too many records.")
        suggestions.append("Add selective filters and pagination.")
        score -= 18

    if "delete" in q and " where " not in q:
        risks.append("DELETE without WHERE is dangerous.")
        suggestions.append("Require explicit filters and transaction safety for destructive queries.")
        score -= 30

    if "update" in q and " where " not in q:
        risks.append("UPDATE without WHERE can modify an entire table.")
        suggestions.append("Add a WHERE clause and consider running inside a transaction.")
        score -= 28

    if dialect == "nosql":
        if any(word in q for word in ["$where", "eval", "function("]):
            risks.append("NoSQL query appears to use dynamic JavaScript-like execution.")
            suggestions.append("Avoid $where/eval-style logic and use indexed structured filters.")
            score -= 20
        if re.search(r"/.*\w.*[/]", q):
            risks.append("Regex search can cause collection scans if it is not index-friendly.")
            suggestions.append("Use text indexes, anchored regex, or a dedicated search service.")
            score -= 12

    if not risks:
        risks.append("No obvious static red flags found by the fallback analyzer.")
        suggestions.append("Use real schema metadata and database planner output for stronger validation.")

    return {"score": max(score, 0), "risks": risks, "suggestions": suggestions}


def planner_insights(planner_result):
    if planner_result.get("status") != "success":
        return []
    plan_text = planner_result.get("plan", "")
    insights = []
    if "Seq Scan" in plan_text:
        insights.append("PostgreSQL planner shows a Sequential Scan. For large tables, this usually means the current schema/indexes do not support the query pattern well.")
    if "Sort" in plan_text:
        insights.append("PostgreSQL planner shows an explicit Sort step. Consider an index that supports both filtering and ordering when the query is frequent.")
    if "Nested Loop" in plan_text:
        insights.append("PostgreSQL planner shows a Nested Loop join. This can be fine for small result sets but risky for large joins without selective indexes.")
    return insights


def build_prompt(schema_text, query, dialect, planner_result):
    planner_context = json.dumps(planner_result, indent=2)
    return f"""
You are QueryGuard AI, a database security and performance reviewer for developers.

User-facing product behavior:
- Think like a tool used before code is merged.
- Explain whether the query is safe and efficient enough for real app usage.
- If the query is too complex for the current schema, recommend schema/index changes.
- Do not invent exact execution time if the engine did not provide it.

Database/query type: {dialect}

Schema or database design context:
```text
{schema_text}
```

Query or ORM/NoSQL request to evaluate:
```text
{query}
```

Docker/database planner result:
```json
{planner_context}
```

Return a concise Markdown report with:
1. Verdict
2. Performance score out of 100
3. Security score out of 100
4. Main risks
5. What the engine/planner says, if available
6. Why this may fail at scale
7. Optimized query or safer access pattern
8. Index or schema redesign suggestions
9. Codex-ready fix prompt
"""


def call_ollama(prompt):
    payload = {
        "model": MODEL_NAME,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
    }
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        OLLAMA_URL,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urllib.request.urlopen(request, timeout=180) as response:
        body = json.loads(response.read().decode("utf-8"))
    return body["message"]["content"]


def fallback_report(schema_file, query, dialect, planner_result):
    analysis = estimate_local_risks(query, dialect)
    engine_insights = planner_insights(planner_result)
    risks = "\n".join(f"- {risk}" for risk in analysis["risks"])
    suggestions = "\n".join(f"- {item}" for item in analysis["suggestions"])
    planner_bullets = "\n".join(f"- {item}" for item in engine_insights) or "- No engine-level insights available."
    if dialect == "nosql":
        schema_ideas = """- If regex search is common, add a text index or move search-heavy fields into a dedicated search service.
- If queries filter and sort together, create a compound index matching that access pattern.
- If documents are too large for list/search pages, split heavy fields or create a lightweight read model."""
    else:
        schema_ideas = """- If search uses `LIKE '%term%'`, consider PostgreSQL `pg_trgm` with a GIN index.
- If the query filters and sorts together, consider a composite index matching the common access pattern.
- If a single table must support many complex search filters, consider a dedicated search table, materialized view, or external search service later."""
    planner_note = json.dumps(planner_result, indent=2)
    return f"""# QueryGuard AI Fallback Report

Ollama was not available, so this report was generated with local rules plus any available Docker planner result.

## Context
- Schema file: `{schema_file.name}`
- Query type: `{dialect}`

## Verdict
Needs review before production.

## Static Performance Score
{analysis["score"]}/100

## Main Risks
{risks}

## Suggestions
{suggestions}

## Engine-Level Insights
{planner_bullets}

## Schema Change Ideas
{schema_ideas}

## Docker Planner Result
```json
{planner_note}
```

## Note
Exact runtime cannot be known from static analysis alone. PostgreSQL `EXPLAIN (FORMAT JSON)` gives real planner structure, but not actual runtime unless `EXPLAIN ANALYZE` is used, which QueryGuard blocks in Phase 1 for safety.
"""


def save_report(report):
    output_path = Path(__file__).parent / "queryguard_report.md"
    output_path.write_text(report, encoding="utf-8")
    return output_path


def main():
    print("QueryGuard AI Prototype")
    print("=======================")

    files = list_input_files()
    if not files:
        print(f"No files found in {INPUT_DIR}")
        print("Add a schema/design file there and run again.")
        sys.exit(1)

    schema_file = choose_file(files)
    schema_text = schema_file.read_text(encoding="utf-8", errors="replace")
    default_dialect = infer_dialect(schema_file, schema_text)
    dialect = choose_dialect(default_dialect)

    query = read_multiline_query()
    if not query:
        print("No query entered.")
        sys.exit(1)

    planner_result = {"status": "not_run", "reason": "Planner is only attempted for SQL/PostgreSQL."}
    if dialect in {"postgresql", "sql"}:
        print("\nTrying local Docker PostgreSQL planner...")
        planner_result = run_postgres_explain(schema_text, query)
        print(f"Planner status: {planner_result['status']}")
        if planner_result["status"] != "success":
            print(f"Planner note: {planner_result.get('reason', 'No reason provided')}")

    prompt = build_prompt(schema_text, query, dialect, planner_result)
    try:
        print(f"\nAnalyzing with Ollama model: {MODEL_NAME}")
        report = call_ollama(prompt)
    except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as exc:
        print(f"\nOllama call failed: {exc}")
        report = fallback_report(schema_file, query, dialect, planner_result)

    output_path = save_report(report)
    print("\n=== Report Preview ===\n")
    print(report)
    print(f"\nSaved report to: {output_path}")


if __name__ == "__main__":
    main()
