"""
=============================================================================
capture_explains.py
Captura automática de planes de ejecución reales:
  - MongoDB: db.orders.explain("executionStats").aggregate(...)
  - PostgreSQL: EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) ...
Guarda los logs en benchmark/results/logs/ como evidencia para revisión.
=============================================================================
"""

import json
import os
import sys
from pathlib import Path
from pymongo import MongoClient
import psycopg2

os.environ["PYTHONIOENCODING"] = "utf-8"
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent
LOGS_DIR = BASE_DIR / "results" / "logs"
LOGS_DIR.mkdir(parents=True, exist_ok=True)

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/benchmark")
PG_HOST = os.getenv("PG_HOST", "localhost")
PG_PORT = int(os.getenv("PG_PORT", "5435"))
PG_DB = os.getenv("PG_DB", "benchmark")
PG_USER = os.getenv("PG_USER", "benchuser")
PG_PASS = os.getenv("PG_PASS", "benchpass")

MONGO_Q1 = [
    {"$unwind": "$items"},
    {"$match": {"items.price": {"$gt": 50}}},
    {"$group": {
        "_id": {"country": "$customer.geo.country", "category": "$items.category"},
        "total_revenue": {"$sum": {"$multiply": ["$items.qty", "$items.price"]}},
        "avg_revenue": {"$avg": {"$multiply": ["$items.qty", "$items.price"]}},
        "count": {"$sum": 1},
    }},
]

MONGO_Q2 = [
    {"$match": {"payment.status": "completed", "timestamp": {"$gte": "2026-01-01T00:00:00Z"}}},
    {"$sort": {"payment.totals.final_total": -1}},
    {"$limit": 1000},
    {"$project": {"order_id": 1, "customer.id": 1, "payment.totals.final_total": 1}},
]

PG_Q1 = """
EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT)
SELECT
    data->'customer'->'geo'->>'country' AS country,
    item->>'category' AS category,
    SUM((item->>'qty')::numeric * (item->>'price')::numeric) AS total_revenue,
    AVG((item->>'qty')::numeric * (item->>'price')::numeric) AS avg_revenue,
    COUNT(*) AS count
FROM orders, jsonb_array_elements(data->'items') AS item
WHERE (item->>'price')::numeric > 50
GROUP BY 1, 2
ORDER BY total_revenue DESC;
"""

PG_Q2 = """
EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT)
SELECT data->>'order_id' AS order_id,
       data->'customer'->>'id' AS customer_id,
       (data->'payment'->'totals'->>'final_total')::numeric AS final_total
FROM orders
WHERE data->'payment'->>'status' = 'completed'
  AND data->>'timestamp' >= '2026-01-01T00:00:00Z'
ORDER BY (data->'payment'->'totals'->>'final_total')::numeric DESC
LIMIT 1000;
"""


def capture_mongo():
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    db = client["benchmark"]
    version = client.server_info().get("version", "unknown")

    for name, pipeline in [("mongo_explain_q1.json", MONGO_Q1), ("mongo_explain_q2.json", MONGO_Q2)]:
        res = db.command(
            "explain",
            {"aggregate": "orders", "pipeline": pipeline, "cursor": {}},
            verbosity="executionStats",
        )
        out = LOGS_DIR / name
        with open(out, "w", encoding="utf-8") as f:
            json.dump({"server_version": version, "explain": res}, f, indent=2, default=str)
        print(f"[OK] MongoDB {name} guardado (MongoDB v{version})")
    client.close()


def capture_postgres():
    conn = psycopg2.connect(
        host=PG_HOST, port=PG_PORT, dbname=PG_DB, user=PG_USER, password=PG_PASS
    )
    with conn.cursor() as cur:
        cur.execute("SELECT version();")
        pg_ver = cur.fetchone()[0]

        for label, setup_sql, query_sql in [
            ("pg_explain_q1.txt", None, PG_Q1),
            ("pg_explain_q2_spill_4mb.txt", "SET work_mem = '4MB';", PG_Q2),
            ("pg_explain_q2_mem_64mb.txt", "SET work_mem = '64MB';", PG_Q2),
        ]:
            if setup_sql:
                cur.execute(setup_sql)
            cur.execute(query_sql)
            lines = [r[0] for r in cur.fetchall()]
            out = LOGS_DIR / label
            with open(out, "w", encoding="utf-8") as f:
                f.write(f"-- {pg_ver}\n")
                if setup_sql:
                    f.write(f"-- {setup_sql}\n")
                f.write("\n".join(lines) + "\n")
            conn.rollback()
            print(f"[OK] PostgreSQL {label} guardado")
    conn.close()


if __name__ == "__main__":
    capture_mongo()
    capture_postgres()
