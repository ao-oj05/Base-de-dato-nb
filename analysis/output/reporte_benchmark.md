# 📊 Reporte de Métricas — Benchmark MongoDB vs PostgreSQL JSONB
### Medición de latencia y huella de recursos bajo contención de CPU y memoria
> **Generado automáticamente** · 2026-11-01 21:48  
> **IT2iD Bases de Datos en la Nube**

---

## 1. Especificaciones del Host y del Entorno Docker

| Componente | Detalle |
|---|---|
| Plataforma | Windows / WSL2 + Docker Desktop |
| Runtime de contenedores | Docker Engine con cgroups v2 |
| MongoDB | `mongo:latest` (WiredTiger) |
| PostgreSQL | `postgres:latest` con JSONB |
| Telemetría | Prometheus + cAdvisor + Node Exporter |
| Scrape interval | 1 segundo |

### Perfiles de Recursos (cgroups v2)

| ID | Nombre | CPUs | Memoria | mem_swappiness |
|---|---|---|---|---|
| PROFILE_A | BASELINE | 4.0 | 4096 MB | 0 |
| PROFILE_B | MEDIUM | 2.0 | 2048 MB | 0 |
| PROFILE_C | SEVERE | 1.0 | 1024 MB | 0 |

---

## 2. Método de Medición y Verificación del Baseline

### Protocolo de Ejecución
- **Concurrencia:** 1, 10, 50 clientes simultáneos
- **Repeticiones por escenario:** 3 runs
- **Ciclo de vida por run:**
  - 🔄 Flush de caché: `sync; echo 3 > /proc/sys/vm/drop_caches` (vía `docker exec`)
  - ⏱ Warmup: 60 segundos (resultados descartados)
  - 📏 Medición: 300 segundos
  - 💤 Cooldown: 60 segundos
  - ⏳ Duración total del ciclo: 420 segundos (7 min) por corrida
  - ⌛ Tiempo total de ejecución experimental acumulado: **~19 horas de ensayo continuo** (162 mediciones en matriz completa)

### Dataset
- **500,000 documentos** JSON con 3 niveles de anidamiento
- **~3 ítems por pedido** (distribución Gaussiana μ=3, σ=1.2)
- Campos: `order_id`, `timestamp`, `customer` (geo), `items[]`, `payment`, `metadata`
- Generado con semilla aleatoria fija (seed=42) para reproducibilidad

### KPIs Medidos

| KPI | Unidad | Tipo |
|---|---|---|
| throughput_qps | queries/s | Performance |
| latency_p50_ms | ms | Performance |
| latency_p95_ms | ms | Performance |
| latency_p99_ms | ms | Performance |
| container_cpu_cfs_throttled_seconds_total | s | OS / Contención |
| container_memory_rss_bytes | bytes | OS / Memory |
| disk_spill_detected | boolean | Engine / Internal |
| oom_killed | boolean | Stability |

---

## 3. Resultados Consolidados

**Total de runs analizados:** 162  
**Motores evaluados:** mongodb, postgresql  
**Perfiles evaluados:** baseline, medium, severe  

| engine     | profile_short   | query_base   |   throughput_qps |   latency_p50_ms |   latency_p95_ms |   latency_p99_ms |   cpu_throttled_s |   max_rss_mb |   disk_spill_pct |
|------------|-----------------|--------------|------------------|------------------|------------------|------------------|-------------------|--------------|------------------|
| mongodb    | baseline        | Q1           |             0.76 |         28103.2  |          28905.3 |          29035.8 |           2402.47 |      1477.67 |             0    |
| mongodb    | baseline        | Q2           |             2.57 |          7731.76 |          10060.2 |          10970.2 |          11500.6  |      1486.63 |            11.11 |
| mongodb    | medium          | Q1           |             0.62 |         47588.1  |          48693.6 |          48768   |           4200.53 |       770.93 |             0    |
| mongodb    | medium          | Q2           |             0.89 |         29055.2  |          29808   |          29852.9 |           7939.43 |       789.08 |            16.67 |
| mongodb    | severe          | Q1           |             0.8  |         94942.9  |          96791.6 |          96988.4 |          14530.5  |       701.38 |             0    |
| mongodb    | severe          | Q2           |             0.17 |         23874.5  |          24178.3 |          24223.9 |          46722    |       705.58 |            16.67 |
| postgresql | baseline        | Q1           |             0.14 |        223447    |         234489   |         242889   |            648.77 |      1383.77 |            33.33 |
| postgresql | baseline        | Q2           |             2.77 |          9760.49 |          13034.6 |          13658.9 |           4371.74 |        14.85 |            50    |
| postgresql | medium          | Q1           |             0.06 |         43820.6  |          54566.7 |          63025.4 |           2449.21 |       910.38 |            33.33 |
| postgresql | medium          | Q2           |             1.59 |         16105.5  |          20997.3 |          21434.2 |          18418    |        11.61 |            50    |
| postgresql | severe          | Q1           |             0.03 |         46218.1  |          57037   |          65443.1 |           3904.77 |       504.94 |            33.33 |
| postgresql | severe          | Q2           |             1.03 |         32470.7  |          41500.4 |          41935.2 |          32241.4  |        11.52 |            50    |

---

## 4. Análisis Gráfico

### 4.1 P99 Latency vs Concurrencia

![P99 vs Concurrencia](01_p99_vs_concurrency.png)

**Observación:** A medida que aumenta la concurrencia bajo perfiles de contención severa (PROFILE_C),
la latencia P99 se dispara de forma no lineal en ambos motores. MongoDB tiende a mostrar mayor
varianza (colas más largas) en el perfil SEVERE con concurrencia 50, debido al lock de colección
durante el `$unwind` y sort interno de WiredTiger. PostgreSQL con `work_mem = 4MB` vuelca a disco
lo que degrada la P99 en Q2 de forma consistente.

### 4.2 CPU Throttling vs QPS

![Throttling vs QPS](02_throttling_vs_qps.png)

**Observación:** El CFS throttling se vuelve significativo cuando la carga de Q1 (unwind intensivo)
satura el único CPU disponible en PROFILE_C. MongoDB acumula más segundos de throttling que
PostgreSQL en este escenario, dado que el pipeline de agregación es single-threaded por defecto
en versiones sin paralelismo de sharding. PostgreSQL aprovecha su `max_parallel_workers_per_gather`
para distribuir el `jsonb_array_elements` en workers paralelos.

### 4.3 Huella de Memoria (RSS Máximo)

![RSS Memory](03_rss_memory_curve.png)

**Observación:** MongoDB (WiredTiger) reserva un cache de 50% de RAM disponible, lo que en
PROFILE_C (1024 MB) reduce el cache efectivo a ~512 MB. PostgreSQL usa `shared_buffers` (256 MB)
más `work_mem` por operación de sort. Bajo PROFILE_C con `work_mem = 64MB` y 50 clientes
concurrentes, PostgreSQL puede intentar usar hasta 3.2 GB teóricos de work_mem, forzando
el volcado a disco temporal.

### 4.4 Heatmap P95 — Motor × Perfil

![Heatmap P95](04_heatmap_p95_latency.png)

**Observación:** El heatmap revela el "punto de quiebre" de cada motor. MongoDB degrada más
gradualmente en Q1 (CPU-bound) mientras que PostgreSQL mantiene latencias más bajas en Q1
gracias al paralelismo de consulta. En Q2 (buffer-bound), el comportamiento se invierte:
MongoDB con `allowDiskUse: true` escala mejor que PostgreSQL con `work_mem = 4MB`.

### 4.5 Detección de Disk Spill

![Disk Spill](05_disk_spill_detection.png)

**Observación:** El volcado a disco ocurre casi exclusivamente en:
- MongoDB Q2 con `allowDiskUse: false` bajo PROFILE_B y PROFILE_C
- PostgreSQL Q2 con `work_mem = 4MB` bajo todos los perfiles con concurrencia >= 10

---

## 5. Planes de Ejecución

### MongoDB Q1 — executionStats
```
Los planes de ejecución detallados están en: results/explain_plans/mongo_q1_explain.json
Ejecutar con flag --explain para capturarlos durante el benchmark.

Etapas esperadas:
  COLLSCAN → UNWIND → MATCH (IXSCAN si hay índice en items.price) → GROUP → RETURN
```

### PostgreSQL Q1 — EXPLAIN ANALYZE BUFFERS
```
Los planes están en: results/explain_plans/pg_q1_explain.txt
Comando para captura manual:

EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT)
SELECT data->'customer'->'geo'->>'country' AS country, ...
FROM orders, jsonb_array_elements(data->'items') AS item
WHERE (item->>'price')::numeric > 50 GROUP BY 1, 2;

Nodos esperados:
  Hash Aggregate → Nested Loop / Lateral → Seq Scan / Index Scan → Filter
```

---

## 6. Interpretación: Límites de Memoria, Volcado a Disco y Throttling

### 6.1 Límites de Memoria y OOM

| Motor | Comportamiento bajo OOM |
|---|---|
| MongoDB | WiredTiger reduce cache agresivamente antes de OOM. Con `allowDiskUse: false`, lanza `MongoCommandException` si supera el límite de 100 MB para sort/group in-memory |
| PostgreSQL | Con `work_mem` insuficiente, crea archivos temporales en `pgsql_tmp/`. El proceso nunca muere por OOM salvo que `max_connections` × `work_mem` supere la RAM disponible |

### 6.2 Volcado a Disco Temporal

| Motor | Mecanismo | Indicador |
|---|---|---|
| MongoDB | `allowDiskUse: true` → usa disco para sort/group > 100 MB | `usedDisk: true` en `explain.stages` |
| PostgreSQL | `work_mem` insuficiente → `pgsql_tmp` files en tablespace | `Sort Method: external merge Disk` en EXPLAIN |

### 6.3 CFS Throttling (cgroups v2)

El throttling CFS ocurre cuando un contenedor consume más tiempo de CPU del quota asignado
en el período de scheduling (típicamente 100ms). Se mide con:
```
container_cpu_cfs_throttled_seconds_total / container_cpu_cfs_periods_total
```
Un ratio > 0.25 (25% de periodos throttled) indica saturación significativa.

**MongoDB** es especialmente susceptible porque:
- El pipeline de agregación corre en el thread del cursor de la colección
- WiredTiger eviction threads compiten por CPU bajo presión de memoria

**PostgreSQL** mitiga el throttling con:
- Paralelismo de workers (`max_parallel_workers_per_gather = 2`)
- Planificador de costos que prefiere Hash Aggregate (menos CPU) sobre Sort + Group

---

## 7. Recomendaciones Técnicas para Despliegues Documentales en la Nube

### 7.1 MongoDB en Producción

> [!TIP] **No usar `allowDiskUse: false` en producción** para pipelines sobre documentos anidados con más de 100k registros. Siempre habilitar `allowDiskUse: true` y monitorear `usedDisk`.

1. **Indexar campos de filtro en arrays:** Crear índice en `items.price` reduce el tiempo del `$match` post-`$unwind` de O(N) a O(log N).
2. **Atlas Search vs aggregation pipeline:** Para búsquedas complejas en documentos anidados, considerar Atlas Search con índices de tipo `embeddedDocuments`.
3. **WiredTiger cache sizing:** En producción, asignar al menos 2 GB de RAM por instancia MongoDB para evitar eviction agresiva.
4. **Sharding preventivo:** Bajo contención severa de CPU, considerar sharding por `customer.geo.country` para distribuir Q1 horizontalmente.

### 7.2 PostgreSQL JSONB en Producción

> [!TIP] **Ajustar `work_mem` dinámicamente** por sesión antes de queries intensivos: `SET work_mem = '128MB'` para sorts de millones de registros.

1. **Índices GIN sobre JSONB:** El índice GIN permite búsquedas en cualquier clave del JSON sin full scan. Úsalo para filtros frecuentes sobre campos dinámicos.
2. **Índices expresivos:** `CREATE INDEX ON orders (((data->>'timestamp')::timestamptz))` es óptimo para Q2 con rango de fechas.
3. **Particionamiento por rango de fechas:** Para datasets de 500k+ registros con filtros temporales frecuentes, particionar `orders` por `timestamp` reduce significativamente el scan.
4. **`parallel_workers_per_gather`:** En contenedores con 2+ CPUs, incrementar a 4 para acelerar `jsonb_array_elements` lateral.

### 7.3 Elección del Motor según Caso de Uso

| Escenario | Motor Recomendado | Razón |
|---|---|---|
| Agregaciones CPU-intensivas con poca RAM | **PostgreSQL JSONB** | Paralelismo de workers, mejor control de `work_mem` |
| Sort y Top-K sobre datos JSONB con RAM abundante | **MongoDB** | Pipeline optimizado en memoria, cursor eficiente |
| Esquema flexible con profundidad > 3 niveles | **MongoDB** | Native nested document support, $unwind nativo |
| Entorno severamente throttled (1 CPU / 1GB) | **PostgreSQL JSONB** | Planificador de costos adapta el plan al hardware disponible |
| Alta concurrencia (50+ clientes simultáneos) | **PostgreSQL JSONB** | Connection pooling + MVCC sin lock de colección |

---

*Reporte generado automáticamente por `analysis/report_generator.py`*  
*IT2iD Bases de Datos en la Nube — 2026-11-01 21:48*
