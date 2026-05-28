# 🛡️ QueryGuard AI Review Report

### 1. Verdict: ❌ REJECTED
This query is a "performance time bomb." While it may work in a development environment with a few rows, it will cause severe latency and potential database outages in a production environment with 2.5 million products.

### 2. Performance Score: 15/100
### 3. Security Score: 100/100
*(Assuming parameters are handled by the application layer; the SQL syntax itself is safe from injection, but inefficient.)*

---

### 4. Main Risks
- **Full Table Scan (Seq Scan):** The use of leading wildcards (`%shirt%`) prevents PostgreSQL from using standard B-Tree indexes on the `name` column.
- **Expensive Memory Sort:** Sorting 2.5 million potential rows by `created_at` after a full scan will likely exceed `work_mem`, forcing the database to swap to disk (External Merge Sort), causing massive I/O spikes.

### 5. Engine/Planner Analysis
The planner confirms a **`Seq Scan`** on the `products` table followed by a **`Sort`** node. 
*Note: The low costs in the provided JSON suggest the planner is operating on a very small dataset or outdated statistics; in a real 2.5M row table, the `Total Cost` would be orders of magnitude higher.*

### 6. Why this will fail at scale
With **2,500,000 rows**:
1. Every single row must be loaded from disk and checked for the string "shirt".
2. If "shirt" matches 50,000 products, the DB must sort all 50,000 records in memory/disk by `created_at` before returning the first result.
3. As traffic increases, this query will saturate Disk I/O and CPU, leading to a "Request Timeout" for all users.

---

### 7. Optimized Query
If you must keep the current schema, limit the result set and avoid `SELECT *`.

```sql
-- Use a LIMIT to prevent massive result sets
-- Selection of specific columns reduces memory overhead
SELECT id, name, price_cents, created_at 
FROM products 
WHERE name LIKE '%shirt%' 
ORDER BY created_at DESC 
LIMIT 20;
```

### 8. Index or Schema Redesign Suggestions
Standard B-Tree indexes do not support `LIKE '%text%'`. You need a **Full Text Search (FTS)** approach:

1. **Create a GIN Index for Trigram search** (allows fast `%substring%` matching):
   ```sql
   CREATE EXTENSION IF NOT EXISTS pg_trgm;
   CREATE INDEX idx_products_name_trgm ON products USING gin (name gin_trgm_ops);
   ```
2. **Composite Index for Sorting:**
   If the `created_at` sort is a hard requirement, a GIN index helps find the rows, but the sort still happens. For high-performance search, consider a dedicated search engine (Elasticsearch/Meilisearch) or a PostgreSQL `tsvector` column.

---

### 9. Codex-ready Fix Prompt
> "Rewrite the PostgreSQL query for searching products by name. Replace the leading wildcard `LIKE '%shirt%'` with a pattern compatible with a `pg_trgm` GIN index to avoid sequential scans. Implement pagination using `LIMIT` and `OFFSET`, and replace `SELECT *` with specific columns to optimize memory usage. Also, provide the SQL command to create the necessary `pg_trgm` extension and GIN index on `products(name)`."