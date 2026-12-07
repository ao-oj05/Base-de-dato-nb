# Medición de métricas en bases documentales: MongoDB frente a PostgreSQL JSONB bajo contención

**Alumna:** Alicia Jacqueline Ocaña Ozuna  
**Matrícula:** 243687  
**Grupo:** IT2iD 7.º A  
**Materia:** Bases de Datos en la Nube  
**Institución:** Universidad Politécnica de Chiapas  
**Fecha:** 6 de diciembre de 2026  

---

## Resumen ejecutivo

- **Objetivo y método:** Evaluar la latencia (P50/P95/P99), *throughput*, throttling CFS, memoria RSS, *spill* a disco y eventos OOM de MongoDB `9.0.4` frente a PostgreSQL `16.15` (`JSONB`) sobre **500,000 documentos** (`orders.json`, `seed=42`) bajo 3 perfiles cgroups v2 (`Baseline` 4 CPU/4 GB, `Medium` 2 CPU/2 GB, `Severe` 1 CPU/1 GB) y 3 concurrencias (`c = 1, 10, 50`).
- **Hallazgos principales:**
  1. **M1 (Latencia P99):** En `Q1 c=1`, MongoDB escala de `1,883.23 ms` (Baseline) a `3,046.29 ms` (Severe), mientras PostgreSQL pasa de `7,786.44 ms` a `11,395.58 ms` y colapsa sin completar consultas en `c=50` (`measurements_consolidated.csv`, Tabla 1). En `Q2` con `LIMIT 1000`, ambos ejecutan *top-K* en RAM (`0` spills), aunque PostgreSQL `Q2_64MB c=1` alcanza `3.12 QPS` frente a `1.88 QPS` de MongoDB `Q2_nodisk`.
  2. **M2 (*Spill* y OOM):** PostgreSQL `Q1` con `work_mem = 4 MB` vuelca `247,720 kB` a disco temporal (`pg_explain_q1.txt`, `spill_delta > 0` en todas las celdas de PG `Q1`), eliminado en reposo con `work_mem = 512 MB` (`pg_explain_q1_512MB_exploratorio.txt`, `-25.1 %`). En `Severe` sin swap `c=50` (`suplementaria_sin_swap_c50.csv`), **PostgreSQL `Q1` registró eventos `oom_kill` (`16, 22, 17`) que mataron procesos internos (`status=oom`, RSS `962.66–962.85 MB`)**, mientras MongoDB terminó en `timeout` (`RSS 669.31–724.13 MB`, `oom_kill_delta = 0`).
  3. **M3 (Huella de CPU):** En `Q1 Baseline c=1`, MongoDB consume `1.78 s/consulta` (`0.0036 s/1k docs`) frente a `7.93 s/consulta` (`0.0159 s/1k docs`) en PostgreSQL (`m3_huella.md`).
- **Desviaciones principales:** (1) matriz principal ejecutada con ventanas `20/90/20 s` en lugar de `60/300/60 s` (protocolo completo solo en las corridas suplementarias §9); (2) `MemorySwap` habilitado por defecto en la matriz principal sin métrica de uso de swap (`memswap_limit = 1024m` aplicado solo en §9); (3) 17 corridas de MongoDB `Q1` en la matriz principal con `cpu_usage_seconds = 0.0` en Prometheus y PostgreSQL con `shared_buffers = 128 MB` / `work_mem = 4 MB` en lugar de `256 MB` / `64 MB` de `init_postgres.sql`. El `docker-compose.yml` actual deshabilita swap en `Severe` (`memswap_limit: 1024m`, commit del 6-dic 15:02, usado en §9); la matriz principal de `Severe` se midió con el swap por defecto de Docker/WSL2 (reproducible con `docker-compose.swap.yml`) y `MemorySwap` de `Medium` no se verificó con `docker inspect`.

---

## Índice

- [Resumen ejecutivo](#resumen-ejecutivo)
- [1. Especificaciones del host y del entorno Docker](#1-especificaciones-del-host-y-del-entorno-docker)
- [2. Método de medición y verificación del baseline](#2-método-de-medición-y-verificación-del-baseline)
- [3. Resultados consolidados](#3-resultados-consolidados)
- [4. Análisis gráfico](#4-análisis-gráfico)
- [5. Planes de ejecución](#5-planes-de-ejecución)
- [6. Interpretación y respuesta a M1, M2 y M3](#6-interpretación-y-respuesta-a-m1-m2-y-m3)
- [7. Recomendaciones técnicas para despliegues documentales en la nube](#7-recomendaciones-técnicas-para-despliegues-documentales-en-la-nube)
- [8. Limitaciones y desviaciones](#8-limitaciones-y-desviaciones)
- [9. Corrida suplementaria sin swap](#9-corrida-suplementaria-sin-swap)
- [Conclusiones](#conclusiones)
- [Anexo A. Respuestas a las preguntas del revisor (Diapositiva 11)](#anexo-a-respuestas-a-las-preguntas-del-revisor-diapositiva-11)
- [Anexo B. Comandos de reproducción](#anexo-b-comandos-de-reproducción)
- [Anexo C. Cumplimiento contra el playbook](#anexo-c-cumplimiento-contra-el-playbook)
- [Anexo D. Historial de revisiones](#anexo-d-historial-de-revisiones)

---

## 1. Especificaciones del host y del entorno Docker

### 1.1 Entorno del host y telemetría

| Componente | Especificación verificada | Rol en el experimento |
|---|---|---|
| Sistema operativo host | Windows 11 + WSL2 (`free -h`: `7.6G` RAM, `2.0G` Swap en `/dev/sdc`, sin `.wslconfig`) | Anfitrión de contenedores y generador de carga |
| Hardware del host | 20 hilos lógicos de CPU · 15.71 GB RAM física | Recursos físicos compartidos del host |
| Runtime de contenedores | Docker Engine con **cgroups v2** y Docker Compose v2 | Aislamiento de CPU (`NanoCpus`) y RAM (`Memory`) |
| Telemetría | cAdvisor + Node Exporter + Prometheus (`scrape_interval: 1s`) | Captura de `container_cpu_cfs_throttled_seconds_total`, `container_cpu_usage_seconds_total` y `container_memory_rss` |

### 1.2 Perfiles de recursos (`docker-compose.yml`, verificados vía `docker inspect`)

| ID | Nombre | CPUs (`NanoCpus`) | Memoria (`Memory`) | `MemorySwap` / `mem_swappiness` |
|---|---|---|---|---|
| `PROFILE_A_BASELINE` | Sin contención (Baseline) | `4.0` | `4096 MB` | `8589934592` bytes (8,192 MB = 2× RAM); `mem_swappiness` no aplica en cgroups v2 (ver §2 y §6) |
| `PROFILE_B_MEDIUM` | Contención media | `2.0` | `2048 MB` | `MemorySwap` de `Medium` no se verificó con `docker inspect`; `mem_swappiness` no aplica en cgroups v2 |
| `PROFILE_C_SEVERE` | Contención severa | `1.0` | `1024 MB` | El `docker-compose.yml` actual deshabilita swap en `Severe` (`memswap_limit: 1024m`, commit del 6-dic 15:02), condición usada en las corridas suplementarias §9 (`MemorySwap = 1073741824` bytes). La matriz principal de `Severe` se midió con el swap por defecto de Docker/WSL2; para reproducir esa condición se usa `docker-compose.swap.yml`. |

### 1.3 Motores y configuración real (`*_details.jsonl`)

| Motor | Imagen / Versión verificada | Configuración observada (`settings`) | Modelo e indexación |
|---|---|---|---|
| **MongoDB** | `mongo:latest` (`9.0.4`, WiredTiger, sin sharding) | `wt_cache_max_bytes = 1,610,612,736` (1,536 MB en Baseline; escala según RAM del perfil) | Colección `orders`; índices simples en `timestamp` y `order_id` |
| **PostgreSQL** | `postgres:16-alpine` (`16.15`) | `shared_buffers = 16384` (128 MB), `work_mem = 4096` (4 MB en Q1; `4MB`/`64MB` por sesión en Q2), `max_parallel_workers_per_gather = 2`, `max_connections = 100` *(ver nota en §8 sobre `init_postgres.sql`)* | Tabla `orders(id UUID PK, data JSONB NOT NULL)`; índices `idx_orders_timestamp`, `idx_orders_order_id` y `idx_orders_gin` (GIN) |

---

## 2. Método de medición y verificación del baseline

- **Dataset y verificación previa:** Ambos motores fueron cargados con `orders.json` (**500,000 documentos JSON**, `synthetic_data_generator.py --seed 42`, 3 niveles de anidamiento, promedio 3 ítems). Antes de cada corrida, `benchmark_runner.py` verificó `docs == 500000` y los límites reales del contenedor con `docker inspect`.
- **Celdas de la matriz (36 vs 54):** El playbook base define 36 celdas (`2 motores × 3 perfiles × 2 queries × 3 concurrencias`); al desdoblar `Q2` en sus 2 variantes de estrés de memoria (`Q2_disk`/`Q2_nodisk` en MongoDB; `Q2_4MB`/`Q2_64MB` en PostgreSQL), la matriz experimental efectiva es de **54 celdas** (`18` por perfil × `3` repeticiones = **162 corridas**).
- **Celda piloto (Diapositiva 13):** Antes de la matriz completa se validó la celda piloto (`postgresql`, `PROFILE_A_BASELINE`, `Q1`, `c=1`, `run=1`, ventana `10s / 30s / 10s`), obteniendo `n_ok=4`, `throughput_qps=0.133`, `latency_p50_ms=7036.04 ms`, `latency_p95_ms=9258.47 ms`, `latency_p99_ms=9506.63 ms`, `cpu_throttled_seconds=0.0 s`, `max_rss_mb=77.53 MB`, `spill_delta=78`, `cpu_usage_seconds=36.222 s`, `status=spill`, validada como **`VÁLIDO`** por `validate_csv.py --measure 30`.
- **Ventanas de ejecución y timeout por consulta:** Frente al protocolo ideal del playbook (`60s warmup / 300s medición / 60s cooldown`), las 3 pasadas completas usaron ventanas acotadas (`20s warmup / 90s medición / 20s cooldown`) y `QUERY_TIMEOUT_S = 120s` por consulta individual. Las corridas donde ninguna consulta terminó dentro de la ventana de 90 s se registraron con métricas de latencia vacías (`status=error`, tasa de no completadas aparte) y nunca con ceros ni centinelas.
- **Flush de caché (`cache_flush_ok`):** Antes de cada corrida, `benchmark_runner.py` intenta `sync; echo 3 > /proc/sys/vm/drop_caches` vía `docker exec` y, si falla por permisos, recurre a un contenedor auxiliar privilegiado `alpine`. En los 170 registros `*_details.jsonl` (piloto + 162 corridas + reintentos) `cache_flush_ok` fue `true`.
- **`mem_swappiness` y swap en WSL2:** La directiva `mem_swappiness` de cgroups v1 no existe en Docker bajo cgroups v2. Además, en Baseline `docker inspect` confirmó `HostConfig.MemorySwap = 8589934592` (2× `Memory`) y WSL2 dispone de `2.0G` de swap (`/dev/sdc`). No obstante, no se capturó ninguna métrica de uso efectivo de swap durante las corridas, por lo que su participación real queda sin verificar en la matriz principal.
- **Esquema real de Q2 (`payment.totals.final_total`):** El playbook abrevia el campo como `payment.final_total`, mientras que la ruta real en `orders.json`, `queries/` y `benchmark_runner.py` es `payment.totals.final_total` (idéntica en ambos motores).
- **Resumen estadístico:** Cada celda (`motor × perfil × query_id × concurrencia`) se resume con **mediana** y rango **mín–máx** de las 3 repeticiones. Las corridas sin consultas completadas o con fallo de telemetría se excluyen de promedios/medianas de latencia o throttling (`—`).

---

## 3. Resultados consolidados

Las 3 pasadas completas (`[1, 2, 3]`) consolidan **162 filas** (54 celdas × 3 repeticiones, `validate_csv.py --measure 90` = **`VÁLIDO`**: `119 ok`, `13 spill`, `30 error`). Las celdas con `—` en latencia no completaron consultas dentro de la ventana de 90 s; las celdas con `—` en `Δ Throttling` presentaron fallo de telemetría (`cpu_usage_seconds = 0.0` en `*_details.jsonl`, marcado como no medido). Las celdas con `P99 fiable = No (P99≈max)` tuvieron `< 100` consultas completadas en total.

### Tabla 1. Resultados por celda (mediana y mín–máx de las 3 repeticiones)

| Motor      | Perfil             | Query     |   Conc |   Runs |   OK/Spill | QPS med (min-max)   | P50 ms med (min-max)            | P95 ms med (min-max)            | P99 ms med (min-max)            | Δ Throttling s med        | Max RSS MB med            | P99 fiable   |
|:-----------|:-------------------|:----------|-------:|-------:|-----------:|:--------------------|:--------------------------------|:--------------------------------|:--------------------------------|:--------------------------|:--------------------------|:-------------|
| mongodb    | PROFILE_A_BASELINE | Q1        |      1 |      3 |          3 | 0.58 (0.58–0.59)    | 1696.86 (1690.94–1699.65)       | 1823.60 (1812.94–1834.74)       | 1883.23 (1861.43–1899.59)       | 0.00 (0.00–0.00)          | 910.15 (906.19–910.75)    | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q1        |     10 |      3 |          3 | 0.89 (0.89–0.89)    | 12014.39 (11152.99–12173.37)    | 12974.39 (12322.46–13028.31)    | 13267.34 (12463.78–13270.60)    | 625.45 (563.91–687.00)    | 979.12 (975.67–993.53)    | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q1        |     50 |      3 |          3 | 0.56 (0.56–0.56)    | 69066.83 (65744.68–73906.96)    | 74709.83 (71495.52–79631.96)    | 75279.56 (75194.07–80554.84)    | 1414.21 (1401.53–1427.13) | 1139.66 (1132.37–1146.71) | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q2_disk   |      1 |      3 |          3 | 1.80 (1.80–1.81)    | 539.19 (538.78–541.82)          | 685.07 (661.51–711.62)          | 786.87 (786.39–815.19)          | 0.00 (0.00–0.00)          | 1144.02 (995.86–1156.00)  | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q2_disk   |     10 |      3 |          3 | 2.99 (2.90–3.00)    | 3298.92 (3272.47–3406.14)       | 3790.55 (3709.49–3883.39)       | 3979.79 (3815.97–3998.69)       | 565.01 (564.10–567.67)    | 1152.96 (1152.56–1158.17) | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q2_disk   |     50 |      3 |          3 | 2.38 (2.31–2.39)    | 20478.46 (19544.64–20552.59)    | 27292.87 (26190.37–27537.54)    | 29665.11 (28163.93–30743.00)    | 1404.48 (1387.59–1432.43) | 1142.91 (1142.58–1143.14) | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk |      1 |      3 |          3 | 1.88 (1.87–1.91)    | 519.36 (511.78–527.05)          | 634.19 (630.57–671.55)          | 723.10 (722.50–763.82)          | 0.00 (0.00–0.00)          | 1153.52 (1148.32–1156.00) | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk |     10 |      3 |          3 | 2.98 (2.97–3.06)    | 3315.00 (3211.68–3350.52)       | 3705.09 (3617.73–3727.00)       | 3847.34 (3815.96–3934.45)       | 559.26 (556.58–564.95)    | 1160.04 (1151.91–1162.93) | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk |     50 |      3 |          3 | 2.40 (2.32–2.59)    | 20144.98 (19094.21–20407.57)    | 26335.38 (24300.04–27724.36)    | 28183.50 (26913.01–30940.99)    | 1428.19 (1402.32–1444.00) | 1142.38 (1140.64–1143.97) | Sí           |
| mongodb    | PROFILE_B_MEDIUM   | Q1        |      1 |      3 |          3 | 0.52 (0.51–0.54)    | 1909.98 (1856.42–1923.36)       | 2009.83 (1978.16–2126.70)       | 2060.36 (2052.47–2191.13)       | —                         | 786.88 (651.47–801.02)    | Sí           |
| mongodb    | PROFILE_B_MEDIUM   | Q1        |     10 |      3 |          3 | 0.44 (0.44–0.44)    | 22400.03 (22198.59–22449.88)    | 23902.74 (23509.23–24789.52)    | 24125.35 (23651.91–24850.38)    | —                         | 813.16 (812.84–819.03)    | Sí           |
| mongodb    | PROFILE_B_MEDIUM   | Q1        |     50 |      3 |          0 | —                   | —                               | —                               | —                               | 1532.34 (1530.06–1534.62) | 908.17 (901.60–910.91)    | No (P99≈max) |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk   |      1 |      3 |          3 | 0.31 (0.30–0.31)    | 3243.15 (3174.30–3253.43)       | 3528.71 (3330.73–3764.57)       | 3761.71 (3516.96–3970.93)       | 0.90 (0.79–1.36)          | 962.39 (914.15–968.64)    | No (P99≈max) |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk   |     10 |      3 |          3 | 0.56 (0.44–0.56)    | 19884.97 (18908.40–20615.28)    | 21217.26 (19708.16–21625.46)    | 21276.94 (19728.01–21649.14)    | 579.91 (558.11–585.05)    | 958.04 (920.72–962.57)    | Sí           |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk   |     50 |      3 |          1 | 0.56 (0.56–0.56)    | 55699.83 (55699.83–55699.83)    | 55757.98 (55757.98–55757.98)    | 55768.42 (55768.42–55768.42)    | 1446.87 (1378.28–1482.52) | 1003.62 (979.32–1007.82)  | No (P99≈max) |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk |      1 |      3 |          3 | 0.30 (0.29–0.32)    | 3292.48 (3074.05–3298.55)       | 3455.67 (3304.75–3988.72)       | 3496.56 (3453.25–4592.19)       | 1.00 (0.92–1.10)          | 892.26 (872.84–896.14)    | No (P99≈max) |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk |     10 |      3 |          3 | 0.44 (0.44–0.44)    | 20120.71 (19541.04–20257.43)    | 20809.37 (20442.42–22058.42)    | 20821.12 (20445.15–22068.60)    | 593.15 (586.77–600.58)    | 939.16 (937.82–950.06)    | Sí           |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk |     50 |      3 |          1 | 1.11 (1.11–1.11)    | 54841.88 (54841.88–54841.88)    | 58345.80 (58345.80–58345.80)    | 58359.82 (58359.82–58359.82)    | 1409.29 (1276.17–3585.72) | 995.51 (977.66–1010.31)   | Sí           |
| mongodb    | PROFILE_C_SEVERE   | Q1        |      1 |      3 |          3 | 0.46 (0.44–0.46)    | 2005.21 (2004.38–2112.04)       | 2873.40 (2860.78–2971.81)       | 3046.29 (3033.06–3059.53)       | —                         | 569.73 (557.94–575.59)    | Sí           |
| mongodb    | PROFILE_C_SEVERE   | Q1        |     10 |      3 |          3 | 0.22 (0.22–0.22)    | 41286.98 (40821.04–42925.59)    | 43736.21 (43233.90–44073.92)    | 44074.71 (43844.41–44346.54)    | —                         | 572.46 (568.84–580.95)    | No (P99≈max) |
| mongodb    | PROFILE_C_SEVERE   | Q1        |     50 |      3 |          0 | —                   | —                               | —                               | —                               | 1579.77 (1574.48–1585.06) | 689.94 (639.60–690.12)    | No (P99≈max) |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk   |      1 |      3 |          3 | 0.14 (0.14–0.16)    | 6743.61 (6584.58–6972.31)       | 7787.75 (7001.05–7824.37)       | 7886.99 (7047.43–8035.06)       | 21.45 (18.79–21.85)       | 595.57 (590.56–603.05)    | No (P99≈max) |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk   |     10 |      3 |          3 | 0.11 (0.11–0.22)    | 58502.95 (54855.08–68709.01)    | 58509.91 (56294.54–68718.49)    | 58510.39 (56316.53–68719.45)    | 705.14 (697.04–722.44)    | 598.73 (596.77–603.11)    | No (P99≈max) |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk   |     50 |      3 |          0 | —                   | —                               | —                               | —                               | 1446.00 (1402.64–1455.98) | 638.75 (637.20–655.53)    | No (P99≈max) |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk |      1 |      3 |          3 | 0.14 (0.14–0.16)    | 7261.23 (6728.79–7402.79)       | 8604.67 (7296.67–8683.88)       | 8736.94 (7530.54–9410.53)       | 22.92 (21.87–25.61)       | 609.98 (607.70–614.04)    | No (P99≈max) |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk |     10 |      3 |          3 | 0.11 (0.11–0.11)    | 67923.62 (59818.87–81600.27)    | 67929.76 (59844.23–81610.09)    | 67931.58 (59858.05–81612.13)    | 718.99 (706.78–754.93)    | 601.18 (577.19–602.56)    | No (P99≈max) |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk |     50 |      3 |          0 | —                   | —                               | —                               | —                               | 1422.38 (1421.87–1445.04) | 621.62 (619.30–636.26)    | No (P99≈max) |
| postgresql | PROFILE_A_BASELINE | Q1        |      1 |      3 |          3 | 0.17 (0.17–0.19)    | 5511.17 (5194.87–5562.35)       | 7494.13 (6253.67–8186.90)       | 7786.44 (6837.19–8682.32)       | 0.00 (0.00–0.00)          | 78.59 (78.50–78.69)       | No (P99≈max) |
| postgresql | PROFILE_A_BASELINE | Q1        |     10 |      3 |          3 | 0.11 (0.11–0.11)    | 81346.49 (74944.47–90898.31)    | 83002.76 (76827.78–93155.57)    | 83040.54 (76903.74–93609.56)    | 517.46 (293.15–533.48)    | 437.69 (437.66–441.57)    | No (P99≈max) |
| postgresql | PROFILE_A_BASELINE | Q1        |     50 |      3 |          0 | —                   | —                               | —                               | —                               | 1004.85 (282.39–1332.19)  | 1378.36 (1356.54–1378.89) | No (P99≈max) |
| postgresql | PROFILE_A_BASELINE | Q2_4MB    |      1 |      3 |          3 | 3.08 (3.01–3.19)    | 313.88 (308.39–319.20)          | 391.65 (355.11–433.38)          | 468.74 (392.70–511.76)          | 0.00 (0.00–0.00)          | 20.35 (20.32–20.36)       | Sí           |
| postgresql | PROFILE_A_BASELINE | Q2_4MB    |     10 |      3 |          3 | 1.89 (1.88–2.02)    | 3955.02 (3846.11–4082.38)       | 8889.78 (8480.63–8994.62)       | 9066.40 (8613.91–9227.05)       | 1049.97 (1043.64–1073.06) | 111.25 (110.67–111.80)    | Sí           |
| postgresql | PROFILE_A_BASELINE | Q2_4MB    |     50 |      3 |          3 | 1.82 (1.82–1.86)    | 29196.41 (28886.54–30897.23)    | 35279.34 (35269.34–36870.91)    | 37755.87 (36102.36–38380.64)    | 1201.87 (1201.59–1230.38) | 371.16 (370.41–371.61)    | Sí           |
| postgresql | PROFILE_A_BASELINE | Q2_64MB   |      1 |      3 |          3 | 3.12 (2.97–3.23)    | 313.01 (304.52–321.44)          | 373.74 (357.22–420.91)          | 425.45 (384.83–493.27)          | 0.00 (0.00–0.00)          | 20.34 (20.32–20.36)       | Sí           |
| postgresql | PROFILE_A_BASELINE | Q2_64MB   |     10 |      3 |          3 | 1.84 (1.81–1.89)    | 4414.00 (4009.65–4792.58)       | 8973.75 (8702.97–8999.62)       | 9034.13 (9033.74–9327.20)       | 1058.58 (1057.57–1072.53) | 110.72 (110.61–111.52)    | Sí           |
| postgresql | PROFILE_A_BASELINE | Q2_64MB   |     50 |      3 |          3 | 1.84 (1.83–1.87)    | 29643.90 (28981.07–30495.55)    | 36283.15 (36177.65–37463.21)    | 38874.99 (36706.45–40253.78)    | 1197.90 (1196.92–1222.12) | 371.39 (370.62–371.75)    | Sí           |
| postgresql | PROFILE_B_MEDIUM   | Q1        |      1 |      3 |          3 | 0.17 (0.14–0.17)    | 5775.18 (5736.93–6503.62)       | 7350.83 (7155.44–9047.04)       | 7457.83 (7384.59–9115.41)       | 17.97 (14.90–18.53)       | 78.44 (78.38–78.73)       | No (P99≈max) |
| postgresql | PROFILE_B_MEDIUM   | Q1        |     10 |      3 |          1 | 0.02 (0.02–0.02)    | 108664.18 (108664.18–108664.18) | 109658.96 (109658.96–109658.96) | 109747.39 (109747.39–109747.39) | 678.50 (650.34–747.49)    | 439.04 (438.01–439.46)    | No (P99≈max) |
| postgresql | PROFILE_B_MEDIUM   | Q1        |     50 |      3 |          0 | —                   | —                               | —                               | —                               | 1460.42 (1360.79–1469.86) | 1359.59 (1356.14–1379.40) | No (P99≈max) |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB    |      1 |      3 |          3 | 1.86 (1.70–2.00)    | 516.80 (487.74–560.75)          | 699.19 (611.61–808.43)          | 767.79 (689.53–911.47)          | 82.67 (81.49–83.89)       | 20.34 (20.30–20.38)       | Sí           |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB    |     10 |      3 |          3 | 1.04 (1.01–1.06)    | 7044.24 (6689.27–8700.14)       | 15994.19 (15733.67–16449.41)    | 16325.35 (16023.71–16647.00)    | 1208.94 (1203.30–1229.47) | 110.90 (110.81–111.28)    | Sí           |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB    |     50 |      3 |          3 | 1.16 (1.16–1.16)    | 44526.85 (39032.94–45010.34)    | 59153.25 (57968.36–61368.78)    | 61757.54 (59878.36–65217.61)    | 1305.36 (1280.81–1341.70) | 371.14 (370.95–371.34)    | Sí           |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB   |      1 |      3 |          3 | 1.78 (1.64–1.98)    | 551.76 (496.12–596.25)          | 754.78 (633.68–820.75)          | 803.51 (684.10–972.14)          | 81.36 (80.54–81.92)       | 20.38 (20.24–20.67)       | Sí           |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB   |     10 |      3 |          3 | 1.03 (1.00–1.04)    | 8099.02 (7003.39–8202.98)       | 15995.33 (15701.92–16258.33)    | 16321.54 (16103.06–16935.70)    | 1209.44 (1198.37–1217.50) | 110.84 (110.68–111.52)    | Sí           |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB   |     50 |      3 |          3 | 1.14 (1.14–1.16)    | 44761.28 (40879.59–44996.44)    | 58601.82 (58285.74–59953.99)    | 62232.78 (61349.81–62849.91)    | 1305.82 (1294.48–1323.25) | 371.12 (371.11–371.15)    | Sí           |
| postgresql | PROFILE_C_SEVERE   | Q1        |      1 |      3 |          3 | 0.10 (0.09–0.10)    | 10424.96 (10306.81–10816.10)    | 11253.98 (10851.50–13446.99)    | 11395.58 (10958.37–13460.98)    | 59.42 (51.29–64.17)       | 77.38 (76.83–77.48)       | No (P99≈max) |
| postgresql | PROFILE_C_SEVERE   | Q1        |     10 |      3 |          0 | —                   | —                               | —                               | —                               | 966.13 (844.92–979.06)    | 414.83 (410.66–416.45)    | No (P99≈max) |
| postgresql | PROFILE_C_SEVERE   | Q1        |     50 |      3 |          0 | —                   | —                               | —                               | —                               | 1519.39 (1475.96–1558.04) | 921.69 (921.59–928.91)    | No (P99≈max) |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB    |      1 |      3 |          3 | 0.69 (0.68–0.71)    | 1409.82 (1391.34–1420.12)       | 1892.16 (1701.00–1900.42)       | 1983.14 (1845.81–2133.45)       | 174.65 (174.56–176.91)    | 20.14 (20.08–20.33)       | Sí           |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB    |     10 |      3 |          3 | 0.52 (0.52–0.62)    | 18500.70 (17603.33–18799.28)    | 27546.67 (24236.11–28225.47)    | 27807.86 (24711.04–28696.88)    | 1102.29 (1076.58–1142.96) | 109.88 (108.82–110.00)    | Sí           |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB    |     50 |      3 |          3 | 0.56 (0.56–0.56)    | 81096.45 (80533.80–82797.27)    | 81856.48 (81188.06–84003.64)    | 82389.72 (81783.49–84246.68)    | 1050.56 (1026.47–1087.81) | 370.28 (369.91–370.90)    | Sí           |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB   |      1 |      3 |          3 | 0.70 (0.68–0.71)    | 1419.97 (1404.53–1488.99)       | 1781.44 (1679.94–1803.67)       | 1849.18 (1799.39–1908.48)       | 175.89 (174.58–177.38)    | 20.12 (20.11–21.44)       | Sí           |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB   |     10 |      3 |          3 | 0.49 (0.46–0.57)    | 18390.64 (17504.02–18595.24)    | 25923.61 (24747.57–26783.72)    | 26540.72 (25300.93–27775.38)    | 1126.79 (1113.69–1186.30) | 110.11 (108.82–110.61)    | Sí           |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB   |     50 |      3 |          3 | 0.56 (0.56–0.56)    | 82687.01 (81399.74–84992.34)    | 83648.74 (81853.12–85803.86)    | 83849.69 (82103.33–86042.20)    | 1006.77 (1000.95–1011.50) | 370.86 (370.82–371.06)    | Sí           |

`container_cpu_cfs_throttled_seconds_total` acumula el tiempo de throttling de todos los hilos del cgroup, por lo que un delta puede superar la duración de la ventana (p. ej. 1,414 s en 90 s). El valor de 3,585.72 s (Mongo Medium `Q2_nodisk c=50`) es atípico respecto a sus repeticiones (1,276–3,585 s) y no se usa para conclusiones.

### Tabla 2. Tasa de corridas sin completar (90 s), eventos de spill y OOM por celda

*(Nota: `status=error` en las corridas de `c=50` y `c=10` refleja que ninguna consulta alcanzó a completarse dentro de la ventana de 90 s —con `QUERY_TIMEOUT_S = 120s`—, no un fallo o caída del motor. La evidencia detallada por corrida reside en `results/results_*_details.jsonl` y los planes en `results/logs/`.)*

| Motor      | Perfil             | Query     |   Conc |   Runs |   ok |   spill |   oom |   timeout |   error |   Sin completar 90s (%) |   spill_delta sum |   oom_kill_delta sum |
|:-----------|:-------------------|:----------|-------:|-------:|-----:|--------:|------:|----------:|--------:|------------------------:|------------------:|---------------------:|
| mongodb    | PROFILE_A_BASELINE | Q1        |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q1        |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q1        |     50 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q2_disk   |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q2_disk   |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q2_disk   |     50 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk |     50 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q1        |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q1        |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q1        |     50 |      3 |    0 |       0 |     0 |         0 |       3 |                   100   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk   |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk   |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk   |     50 |      3 |    1 |       0 |     0 |         0 |       2 |                    66.7 |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk |     50 |      3 |    1 |       0 |     0 |         0 |       2 |                    66.7 |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q1        |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q1        |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q1        |     50 |      3 |    0 |       0 |     0 |         0 |       3 |                   100   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk   |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk   |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk   |     50 |      3 |    0 |       0 |     0 |         0 |       3 |                   100   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk |     50 |      3 |    0 |       0 |     0 |         0 |       3 |                   100   |                 0 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q1        |      1 |      3 |    0 |       3 |     0 |         0 |       0 |                     0   |               754 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q1        |     10 |      3 |    0 |       3 |     0 |         0 |       0 |                     0   |               702 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q1        |     50 |      3 |    0 |       0 |     0 |         0 |       3 |                   100   |               171 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q2_4MB    |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q2_4MB    |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q2_4MB    |     50 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q2_64MB   |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q2_64MB   |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q2_64MB   |     50 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q1        |      1 |      3 |    0 |       3 |     0 |         0 |       0 |                     0   |               689 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q1        |     10 |      3 |    0 |       1 |     0 |         0 |       2 |                    66.7 |               357 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q1        |     50 |      3 |    0 |       0 |     0 |         0 |       3 |                   100   |               171 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB    |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB    |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB    |     50 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB   |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB   |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB   |     50 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q1        |      1 |      3 |    0 |       3 |     0 |         0 |       0 |                     0   |               416 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q1        |     10 |      3 |    0 |       0 |     0 |         0 |       3 |                   100   |                94 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q1        |     50 |      3 |    0 |       0 |     0 |         0 |       3 |                   100   |               171 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB    |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB    |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB    |     50 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB   |      1 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB   |     10 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB   |     50 |      3 |    3 |       0 |     0 |         0 |       0 |                     0   |                 0 |                    0 |

---

## 4. Análisis gráfico

![Figura 1: Latencia P99 vs Concurrencia](../analysis/output/01_p99_vs_concurrency.png)  
**Figura 1.** Latencia P99 (mediana y rango mín–máx en ms) frente a la concurrencia (`c = 1, 10, 50`) por perfil, calculada únicamente sobre corridas con consultas completadas. Las celdas sin consultas completadas en 90 s (`mongodb` Medium/Severe `Q1 c=50`, Severe `Q2 c=50`; `postgresql` Baseline/Medium/Severe `Q1 c=50`, Severe `Q1 c=10`) quedan excluidas de la curva y se reportan en la Tabla 2.

![Figura 2: CPU Throttling vs QPS](../analysis/output/02_throttling_vs_qps.png)  
**Figura 2.** Delta de CPU throttled (`cpu_throttled_seconds` en la ventana de 90 s) frente a `throughput_qps`, excluyendo las corridas con fallo de telemetría (`cpu_usage_seconds = 0.0`). Bajo `c=10` y `c=50` el throttling aumenta respecto a `c=1`, aunque entre perfiles depende de la concurrencia y del throughput alcanzado (por ejemplo, en `PG Q2_4MB c=50`: `1,201.87 s` en Baseline, `1,305.36 s` en Medium y `1,050.56 s` en Severe; el valor máximo `3,585.72 s` en Mongo Medium `Q2_nodisk c=50` corresponde a una corrida puntual con alta contención multi-hilo sobre 50 clientes y drenaje).

![Figura 3: Curva de Memoria RSS Máxima](../analysis/output/03_rss_memory_curve.png)  
**Figura 3.** Curva de memoria residente máxima (`max_rss_mb`, mediana en MB) frente a la concurrencia (`c = 1, 10, 50`) para Q1 y Q2. En PostgreSQL `Q1 Baseline`, el RSS crece de forma **sublineal** con la concurrencia (`78.59 MB` en `c=1` → `437.69 MB` en `c=10` → `1,378.36 MB` en `c=50`), mientras MongoDB mantiene su huella acotada por la caché WiredTiger.

![Figura 4: Heatmap de Latencia P95](../analysis/output/04_heatmap_p95_latency.png)  
**Figura 4.** Mapa de calor de la mediana de latencia P95 (ms) desglosado por `perfil × concurrencia` (sin promediar concurrencias ni mezclar corridas sin completar). Los espacios en blanco corresponden a celdas donde ninguna consulta terminó dentro de los 90 s (`postgresql` `Q1 c=50` en los 3 perfiles y `c=10` en Severe; `mongodb` `Q1 c=50` en Medium/Severe y `Q2 c=50` en Severe).

![Figura 5: Separación de eventos Spill vs Sin completar (90 s)](../analysis/output/05_disk_spill_detection.png)  
**Figura 5.** Separación de eventos por escenario (`perfil × concurrencia`): panel izquierdo muestra el porcentaje de corridas con `status=spill` (concentrado en `PG Q1 c=1, 10`), y panel derecho el porcentaje de corridas sin consultas completadas en 90 s (`status=error`, concentrado en `c=50` y `PG Severe Q1 c=10`).

---

## 5. Planes de ejecución

Planes capturados en reposo con `benchmark_runner.py` (`--explain-dir results/logs`) sobre los 500,000 documentos reales, más una captura exploratoria adicional en PostgreSQL Q1 con `work_mem = '512MB'`:

### 5.1 MongoDB `9.0.4` — `explain("executionStats")` (`results/logs/mongo_explain_q1.json` y `q2.json`)

- **Q1 (`mongo_explain_q1.json`):**
  - `$cursor` (`COLLSCAN`): `nReturned = 500,000`, `executionTimeMillisEstimate = 2,057 ms`.
  - `$unwind` (`"$items"`): `nReturned = 1,509,936`, `executionTimeMillisEstimate = 2,275 ms`.
  - `$match` (`items.price > 50`): `nReturned = 1,373,334`, `executionTimeMillisEstimate = 2,701 ms`.
  - `$group` (100 grupos `country × category`): `nReturned = 100`, `executionTimeMillisEstimate = 3,454 ms`.
- **Q2 (`mongo_explain_q2.json`):**
  - Usa índice sobre `timestamp >= '2026-01-01T00:00:00Z'` (`IXSCAN` + filtro `payment.status = 'completed'`), examinando `totalKeysExamined = 250,353` y `totalDocsExamined = 250,353` para devolver `nReturned = 1,000` en `executionTimeMillis = 569 ms`.

### 5.2 PostgreSQL `16.15` — `EXPLAIN (ANALYZE, BUFFERS)` (`results/logs/pg_explain_*.txt`)

- **Q1 con `work_mem = 4MB` (`pg_explain_q1.txt`, `Execution Time = 6,502.725 ms`):**
  - Ejecuta `Parallel Seq Scan on orders` (2 workers, `shared read=103,823`), seguido de `Sort` por `country` con **`Sort Method: external merge Disk: 247,720 kB`** (Worker 0: `259,368 kB`, Worker 1: `262,424 kB`), `Nested Loop` con `Function Scan on jsonb_array_elements` (`500,000` loops, `1,373,334` filas reales), `Incremental Sort` (`external merge Average Disk: 31,671 kB`, `Peak Disk: 31,736 kB`) y `GroupAggregate` (`100` filas, `Buffers: shared hit=114 read=103823, temp read=231791 written=232077`).
  - **Causa del cuello de botella en el planificador:** El planificador estima `16,503,927` filas intermedias frente a `1,373,334` reales (~12× sobreestimación por la cardinalidad por defecto de `jsonb_array_elements`) y solo `100` grupos finales. Con `work_mem = 4MB`, esa estimación empuja hacia `Sort + GroupAggregate` con volcado masivo a disco temporal (`232,077` bloques escritos).
- **Q1 exploratorio con `SET work_mem = '512MB'` (`pg_explain_q1_512MB_exploratorio.txt`, fuera de matriz, `Execution Time = 4,873.257 ms`):**
  - Al elevar `work_mem` a `512 MB` en reposo, el `Sort` pasa a **`Sort Method: quicksort Memory: 250,235 kB`** (Worker 0: `273,750 kB`, Worker 1: `270,903 kB`) y el `Incremental Sort` a `quicksort Memory: 39,909 kB`, eliminando por completo los `temp read/written` (**0 bloques temporales**) y reduciendo el tiempo de ejecución en **25.1 %** (`6,502.7 ms` → `4,873.3 ms`).
- **Q2 (`pg_explain_q2_4MB.txt` y `pg_explain_q2_64MB.txt`):**
  - `Execution Time`: `460.539 ms` (`work_mem = 4MB`) y `304.447 ms` (`work_mem = 64MB`).
  - Ambos usan `Parallel Seq Scan on orders` (`shared read=103,727` / `103,631`) + `Sort` (`Sort Method: top-N heapsort Memory: 275kB`, workers `271–275 kB`) + `Gather Merge` + `Limit (1000 rows)`.
  - Al empujar `LIMIT 1000`, `top-N heapsort` requiere apenas `275 kB` (< `4 MB`), por lo que ni `Q2_4MB` ni `Q2_64MB` derraman a disco (`temp_files = 0`). No se utiliza `idx_orders_timestamp` porque el índice B-Tree está sobre texto `(data->>'timestamp')` mientras Q2 castea `::timestamptz`, además de la baja selectividad (~50 % de la tabla).

---

## 6. Interpretación y respuesta a M1, M2 y M3

### M1. Cambio de latencia P95 y P99 al limitar CPU y memoria
- **MongoDB Q1 (`c=1`):** La mediana de P99 aumenta de `1,883.23 ms` (Baseline, 4 CPU) a `2,060.36 ms` (Medium, 2 CPU, +9.4 %) y a `3,046.29 ms` (Severe, 1 CPU, +61.8 %). En `c=10`, P99 sube de `13,267.34 ms` (Baseline) a `24,125.35 ms` (Medium) y `44,074.71 ms` (Severe). En `c=50`, Baseline completa con P99 mediana `75,279.56 ms`, mientras Medium y Severe no completaron ninguna consulta dentro de la ventana de 90 s.
- **PostgreSQL Q1 (`c=1`):** La mediana de P99 en Baseline (`7,786.44 ms`, rango `6,837.19–8,682.32 ms`) y Medium (`7,457.83 ms`, rango `7,384.59–9,115.41 ms`) presenta rangos solapados (sin degradación clara en `c=1` con 2 CPUs), y sube a `11,395.58 ms` en Severe (+46.4 % frente a Baseline), recordando que en todas estas celdas `< 100` consultas completaron (`P99 ≈ máximo`). En `c=10` pasa a `83,040.54 ms` en Baseline, completa solo 1 de 3 corridas en Medium (`109,747.39 ms`) y 0 en Severe. En `c=50` ninguna corrida completó consultas en los 90 s.
- **Q2 (`c=1` vs `c=50`):** En `Q2_64MB` de PostgreSQL, P99 pasa de `425.45 ms` (Baseline `c=1`) a `38,874.99 ms` (Baseline `c=50`), `62,232.78 ms` (Medium `c=50`) y `83,849.69 ms` (Severe `c=50`). En MongoDB `Q2_disk`, P99 pasa de `786.87 ms` (Baseline `c=1`) a `29,665.11 ms` (Baseline `c=50`), `55,768.42 ms` en la única corrida completada de Medium `c=50`, y 0 completadas en Severe `c=50`.

### M2. Gestión de buffers antes de volcar a disco o fallar por OOM
- **PostgreSQL Q1 vs Q2:** En `Q1`, `spill_delta` (`pg_stat_database.temp_files` en `*_details.jsonl`) fue positivo en **todas las celdas de PG Q1** (`754` en Baseline `c=1`, `702` en Baseline `c=10`, `171` en Baseline `c=50`, `689` en Medium `c=1`, `357` en Medium `c=10`, `171` en Medium `c=50`, `416` en Severe `c=1`, `94` en Severe `c=10`, `171` en Severe `c=50`), respaldado por `external merge Disk: 247,720 kB` en `pg_explain_q1.txt`. En `Q2_4MB` y `Q2_64MB`, `spill_delta = 0` en las 54 corridas porque `top-N heapsort` (275 kB) cabe en `4 MB`.
- **MongoDB Q2 (`allowDiskUse: false` vs `true`):** Con `LIMIT 1000` tras `$sort`, MongoDB aplica *top-K* en memoria (`spill_delta = 0`, `n_memlimit = 0` en todas las corridas). Bajo `Severe c=50`, ambas variantes quedaron sin consultas completadas en la ventana de 90 s, no por límite de 100 MB de `$sort`.
- **Ausencia de `OOMKilled` en la matriz principal (`oom_kill_delta = 0`) frente a `c=50` sin swap:** En la matriz principal (`90 s`, con swap habilitado por defecto), `PG Q1 Severe c=50` alcanzó `921.69 MB` RSS sin registrar OOM (`oom_kill_delta = 0`). En cambio, en la corrida suplementaria `Severe` sin swap de `300 s` (§9.4), `PG Q1 c=50` sí disparó eventos `oom_kill` en `cgroup memory.events` (`16, 22, 17` en `3/3`, `RSS 962.66–962.85 MB`, `status=oom`) que mataron procesos de PostgreSQL, mientras MongoDB terminó en `timeout` (`RSS 669.31–724.13 MB`, `oom_kill_delta = 0`). Este contraste es consistente con que el swap atenuara la presión de memoria en la matriz principal, pero **aún no está probado**, porque la matriz principal no midió uso de swap y comparó ventanas distintas (`90 s` vs `300 s`). Esto limita la separación empírica directa entre *spill* y *OOM* en M2 dentro de la matriz principal.
- **Limitación:** con `LIMIT 1000`, ambos motores resuelven `Q2` con *top-N* en memoria (`275 kB` en PostgreSQL) y no derraman a disco; por ello el contraste de M2 descansa en PG `Q1` con `work_mem = 4 MB`. En MongoDB, `Q1` termina en `$group` con 100 grupos y no produce un volcado comparable.

### M3. Huella de CPU y memoria por consulta y por cada 1,000 documentos

Calculada en `compute_m3.py` a partir de `container_cpu_usage_seconds_total` (solo en celdas con `n_ok >= 3` y telemetría válida `cpu_usage_seconds > 0`), mostrando **ambas normalizaciones**: CPU por consulta (`cpu_s_query_med`) y CPU por 1,000 documentos escaneados (`cpu_s_1k_med`, usando `500,000` en Q1 y PG Q2, y `250,353` en Mongo Q2 según `mongo_explain_q2.json`), más `max_rss_mb` por 1k docs en `c=1`.

**Conclusión comparativa M3:** En **Q1 Baseline `c=1`**, MongoDB consume `1.78 s` de CPU/consulta (`0.0036 s / 1k docs`) frente a `7.93 s/consulta` (`0.0159 s / 1k docs`) de PostgreSQL (~4.4× menos CPU en MongoDB). En **Q2 Baseline `c=1`**, las dos normalizaciones cuentan historias complementarias: por documento escaneado PostgreSQL resulta ligeramente menor (`0.0018–0.0019 s / 1k docs` frente a `0.0022–0.0023 s / 1k docs` en MongoDB), pero **por consulta completada MongoDB gasta menos CPU (`0.55–0.58 s/consulta` frente a `0.92–0.96 s/consulta` en PostgreSQL)** porque su índice reduce los documentos examinados a la mitad (`250,353` vs `500,000`). El RSS de MongoDB (WiredTiger anónimo) y PostgreSQL (`shared_buffers`/page cache) no son directamente comparables.

### Tabla 3. Huella M3 por celda (`analysis/output/m3_huella.md`)

| engine     | profile            | query_id   |   concurrency |   runs |   n_ok_med |   docs_per_query |   cpu_s_query_med |   cpu_s_1k_med |   cpu_s_1k_min |   cpu_s_1k_max |   rss_1k_c1_med |
|:-----------|:-------------------|:-----------|--------------:|-------:|-----------:|-----------------:|------------------:|---------------:|---------------:|---------------:|----------------:|
| mongodb    | PROFILE_A_BASELINE | Q1         |             1 |      3 |         52 |           500000 |            1.7841 |         0.0036 |         0.0036 |         0.0036 |          1.8203 |
| mongodb    | PROFILE_A_BASELINE | Q1         |            10 |      3 |         80 |           500000 |            5.6695 |         0.0113 |         0.009  |         0.0137 |        nan      |
| mongodb    | PROFILE_A_BASELINE | Q1         |            50 |      3 |         50 |           500000 |            7.1757 |         0.0144 |         0.0143 |         0.0145 |        nan      |
| mongodb    | PROFILE_A_BASELINE | Q2_disk    |             1 |      3 |        162 |           250353 |            0.5788 |         0.0023 |         0.0023 |         0.0023 |          4.5696 |
| mongodb    | PROFILE_A_BASELINE | Q2_disk    |            10 |      3 |        269 |           250353 |            1.3397 |         0.0054 |         0.0053 |         0.0055 |        nan      |
| mongodb    | PROFILE_A_BASELINE | Q2_disk    |            50 |      3 |        214 |           250353 |            1.6689 |         0.0067 |         0.0066 |         0.0069 |        nan      |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk  |             1 |      3 |        169 |           250353 |            0.5474 |         0.0022 |         0.0022 |         0.0022 |          4.6076 |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk  |            10 |      3 |        268 |           250353 |            1.3207 |         0.0053 |         0.0052 |         0.0054 |        nan      |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk  |            50 |      3 |        216 |           250353 |            1.6667 |         0.0067 |         0.0062 |         0.0069 |        nan      |
| mongodb    | PROFILE_B_MEDIUM   | Q1         |             1 |      3 |         47 |           500000 |          nan      |       nan      |       nan      |       nan      |          1.5738 |
| mongodb    | PROFILE_B_MEDIUM   | Q1         |            10 |      3 |         40 |           500000 |          nan      |       nan      |       nan      |       nan      |        nan      |
| mongodb    | PROFILE_B_MEDIUM   | Q1         |            50 |      3 |          0 |           500000 |          nan      |       nan      |       nan      |       nan      |        nan      |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk    |             1 |      3 |         28 |           250353 |            3.515  |         0.014  |         0.0138 |         0.0144 |          3.8441 |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk    |            10 |      3 |         50 |           250353 |            3.6479 |         0.0146 |         0.0145 |         0.0178 |        nan      |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk    |            50 |      3 |          0 |           250353 |            3.5841 |         0.0143 |         0.0143 |         0.0143 |        nan      |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk  |             1 |      3 |         27 |           250353 |            3.5632 |         0.0142 |         0.0135 |         0.0152 |          3.564  |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk  |            10 |      3 |         40 |           250353 |            4.5354 |         0.0181 |         0.018  |         0.0183 |        nan      |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk  |            50 |      3 |          0 |           250353 |            4.5051 |         0.018  |         0.018  |         0.018  |        nan      |
| mongodb    | PROFILE_C_SEVERE   | Q1         |             1 |      3 |         41 |           500000 |          nan      |       nan      |       nan      |       nan      |          1.1395 |
| mongodb    | PROFILE_C_SEVERE   | Q1         |            10 |      3 |         20 |           500000 |          nan      |       nan      |       nan      |       nan      |        nan      |
| mongodb    | PROFILE_C_SEVERE   | Q1         |            50 |      3 |          0 |           500000 |          nan      |       nan      |       nan      |       nan      |        nan      |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk    |             1 |      3 |         13 |           250353 |            6.8567 |         0.0274 |         0.0255 |         0.0276 |          2.3789 |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk    |            10 |      3 |         10 |           250353 |            9.1116 |         0.0364 |         0.0179 |         0.0364 |        nan      |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk    |            50 |      3 |          0 |           250353 |          nan      |       nan      |       nan      |       nan      |        nan      |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk  |             1 |      3 |         13 |           250353 |            6.9131 |         0.0276 |         0.0252 |         0.0277 |          2.4365 |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk  |            10 |      3 |         10 |           250353 |            8.9858 |         0.0359 |         0.0359 |         0.0359 |        nan      |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk  |            50 |      3 |          0 |           250353 |          nan      |       nan      |       nan      |       nan      |        nan      |
| postgresql | PROFILE_A_BASELINE | Q1         |             1 |      3 |         15 |           500000 |            7.9307 |         0.0159 |         0.0153 |         0.0163 |          0.1572 |
| postgresql | PROFILE_A_BASELINE | Q1         |            10 |      3 |         10 |           500000 |           28.5324 |         0.0571 |         0.0449 |         0.0573 |        nan      |
| postgresql | PROFILE_A_BASELINE | Q1         |            50 |      3 |          0 |           500000 |          nan      |       nan      |       nan      |       nan      |        nan      |
| postgresql | PROFILE_A_BASELINE | Q2_4MB     |             1 |      3 |        277 |           500000 |            0.9628 |         0.0019 |         0.0019 |         0.0019 |          0.0407 |
| postgresql | PROFILE_A_BASELINE | Q2_4MB     |            10 |      3 |        170 |           500000 |            2.1254 |         0.0043 |         0.0039 |         0.0043 |        nan      |
| postgresql | PROFILE_A_BASELINE | Q2_4MB     |            50 |      3 |        164 |           500000 |            2.1678 |         0.0043 |         0.0043 |         0.0044 |        nan      |
| postgresql | PROFILE_A_BASELINE | Q2_64MB    |             1 |      3 |        281 |           500000 |            0.9202 |         0.0018 |         0.0018 |         0.002  |          0.0407 |
| postgresql | PROFILE_A_BASELINE | Q2_64MB    |            10 |      3 |        166 |           500000 |            2.1709 |         0.0043 |         0.0042 |         0.0045 |        nan      |
| postgresql | PROFILE_A_BASELINE | Q2_64MB    |            50 |      3 |        166 |           500000 |            2.1551 |         0.0043 |         0.0042 |         0.0043 |        nan      |
| postgresql | PROFILE_B_MEDIUM   | Q1         |             1 |      3 |         15 |           500000 |            7.7374 |         0.0155 |         0.0154 |         0.0162 |          0.1569 |
| postgresql | PROFILE_B_MEDIUM   | Q1         |            10 |      3 |          0 |           500000 |          nan      |       nan      |       nan      |       nan      |        nan      |
| postgresql | PROFILE_B_MEDIUM   | Q1         |            50 |      3 |          0 |           500000 |          nan      |       nan      |       nan      |       nan      |        nan      |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB     |             1 |      3 |        167 |           500000 |            1.0915 |         0.0022 |         0.002  |         0.0023 |          0.0407 |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB     |            10 |      3 |         94 |           500000 |            1.9188 |         0.0038 |         0.0038 |         0.0039 |        nan      |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB     |            50 |      3 |        104 |           500000 |            1.7226 |         0.0034 |         0.0034 |         0.0035 |        nan      |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB    |             1 |      3 |        160 |           500000 |            1.1109 |         0.0022 |         0.002  |         0.0024 |          0.0408 |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB    |            10 |      3 |         93 |           500000 |            1.9543 |         0.0039 |         0.0038 |         0.004  |        nan      |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB    |            50 |      3 |        103 |           500000 |            1.7537 |         0.0035 |         0.0035 |         0.0035 |        nan      |
| postgresql | PROFILE_C_SEVERE   | Q1         |             1 |      3 |          9 |           500000 |            9.6781 |         0.0194 |         0.0192 |         0.0204 |          0.1548 |
| postgresql | PROFILE_C_SEVERE   | Q1         |            10 |      3 |          0 |           500000 |          nan      |       nan      |       nan      |       nan      |        nan      |
| postgresql | PROFILE_C_SEVERE   | Q1         |            50 |      3 |          0 |           500000 |          nan      |       nan      |       nan      |       nan      |        nan      |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB     |             1 |      3 |         62 |           500000 |            1.4418 |         0.0029 |         0.0028 |         0.003  |          0.0403 |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB     |            10 |      3 |         47 |           500000 |            1.9109 |         0.0038 |         0.0032 |         0.0039 |        nan      |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB     |            50 |      3 |         50 |           500000 |            1.7911 |         0.0036 |         0.0036 |         0.0036 |        nan      |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB    |             1 |      3 |         63 |           500000 |            1.425  |         0.0028 |         0.0028 |         0.003  |          0.0402 |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB    |            10 |      3 |         44 |           500000 |            2.0604 |         0.0041 |         0.0035 |         0.0044 |        nan      |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB    |            50 |      3 |         50 |           500000 |            1.8019 |         0.0036 |         0.0036 |         0.0036 |        nan      |

---

## 7. Recomendaciones técnicas para despliegues documentales en la nube

*(Acotadas a este host Windows 11/WSL2, ventanas `20/90/20 s` en la matriz principal y `60/300/60 s` en la corrida suplementaria §9, 3 repeticiones.)*

1. **Ajustar `work_mem` en agregaciones JSONB sin `LIMIT` (evidencia directa en PG `Q1`, `pg_explain_q1.txt` y `pg_explain_q1_512MB_exploratorio.txt`):** Con `work_mem = 4 MB`, `Q1` derramó `247,720 kB` a disco (`232,077` bloques temporales escritos); al subir `work_mem` a `512 MB` en reposo, el `Sort` pasó a `quicksort` en memoria (`0` bloques temporales) y redujo el tiempo de `6,502.7 ms` a `4,873.3 ms` (-25.1 %). Para cargas analíticas similares conviene dimensionar `work_mem` por sesión junto con un *pool* de conexiones acotado.
2. **Evaluar índices funcionales por tipo exacto en filtros temporales JSONB (hipótesis a probar):** En `Q2`, MongoDB examinó `250,353` documentos mediante índice (`569 ms` en reposo), mientras PostgreSQL ejecutó `Parallel Seq Scan` sobre `500,000` filas (`304–460 ms` en reposo) porque `idx_orders_timestamp` indexa texto y `::timestamptz` no es `IMMUTABLE` sobre texto. Como hipótesis, almacenar `timestamp` en una columna tipada `timestamptz` o comparar cadenas ISO-8601 en texto permitiría aprovechar el B-Tree.
3. **Limitar la concurrencia máxima bajo restricciones estrictas de CPU (`1.0–2.0` vCPU) (evidencia en Tabla 1 y Tabla 2):** En `Severe (1 CPU)` con `c=50`, ninguno de los dos motores logró completar consultas dentro de la ventana de 90 s en `Q1` (ni MongoDB en `Q2`), acumulando `1,422–1,584 s` de throttling CFS. Acotar el paralelismo en aplicación mantiene el sistema en zonas operativas (`c=1` o `c=10`).
4. **Explotar `LIMIT` junto a `ORDER BY` / `$sort` para *top-K* en RAM (observado en `Q2`; el comportamiento sin `LIMIT` queda como hipótesis):** Con `LIMIT 1000`, `top-N heapsort` (`275 kB` en PostgreSQL) y `$sort + $limit` en MongoDB evitaron cualquier volcado a disco (`spill_delta = 0`), alcanzando en `Baseline c=1` `3.12 QPS` (`PG Q2_64MB`) y `1.88 QPS` (`Mongo Q2_nodisk`).

---

## 8. Limitaciones y desviaciones

Todos los resultados de este reporte provienen de las corridas registradas en `results/` con `benchmark_runner.py` v2, validadas con `validate_csv.py`.

1. **Ventanas reducidas y sesgo de truncamiento:** Se utilizaron ventanas de `20s warmup / 90s medición / 20s cooldown` y `QUERY_TIMEOUT_S = 120s` en lugar de `60s / 300s / 60s` del playbook. En celdas saturadas donde pocas consultas terminan en 90 s (`< 100` muestras), `P99 ≈ máximo` y las latencias reportadas están **truncadas hacia abajo** (solo cuentan las consultas que alcanzaron a completar dentro de la ventana).
2. **Swap en WSL2/Docker (`MemorySwap`) sin métrica de uso en la matriz principal:** `docker inspect` (`results/logs/docker_inspect_limits.txt`) mostró `MemorySwap = 8589934592` (2× RAM en Baseline) y WSL2 tiene `2.0G` de swap (`/dev/sdc`). El `docker-compose.yml` actual deshabilita swap en `Severe` (`memswap_limit: 1024m`, commit del 6-dic 15:02), condición usada en las corridas suplementarias §9; la matriz principal de `Severe` se midió con el swap por defecto de Docker/WSL2 (para reproducir esa condición se usa `docker-compose.swap.yml`), y `MemorySwap` de `Medium` no se verificó con `docker inspect`. En la matriz principal (`90 s`) `PG Q1 Severe c=50` llegó a `921.69 MB` RSS sin OOM, mientras que sin swap (`300 s`, §9.4) registró `oom_kill_delta = 16, 22, 17` (`RSS 962.66–962.85 MB`) y MongoDB terminó en `timeout` (`RSS 669.31–724.13 MB`). Aunque esto es consistente con que el swap atenuara la presión, no está probado en la matriz principal por falta de métrica de uso de swap y por la diferencia de ventanas (`90 s` vs `300 s`). Además, en `PG Q1 c=50` sin swap (§9.4), `spill_delta` (`-3228, 0, 0`) no es medible porque los contadores de `pg_stat_database` se reiniciaron tras el OOM, y `disk_spill=False` en esas 3 filas no es confiable.
3. **Reintentos en la Pasada 2 (8 celdas con doble registro en `results_*_r2_details.jsonl`):** Según `results/*_details.jsonl` y `results/noche.log`, en la Pasada 2 quedaron registrados dos intentos para 8 celdas (`postgresql Baseline Q1 c=50`, `mongodb Medium Q1/Q2_nodisk/Q2_disk c=50`, `postgresql Medium Q1 c=10, c=50`, `mongodb Severe Q1/Q2_nodisk c=50`), habiendo terminado el primero con `status=error` (sin evidencia en el log sobre la causa específica más allá del estado `error` y `0` consultas completadas en 90 s). Al relanzar `run_pass.ps1 -Run 2` (`results/noche.log`, `23:16:09`), `benchmark_runner.py` omitió las celdas `ok`/`spill` y reejecutó únicamente esas 8 celdas `error`: en el segundo registro `mongodb Medium Q2_nodisk` y `Q2_disk` (`c=50`) pasaron a `status=ok` y las otras 6 permanecieron en `error`. `consolidate.py` (`clean()`, ordenando por no-error y aplicando `drop_duplicates(..., keep="first")`) conservó el registro `ok` en esas dos celdas y el primer `error` en las seis restantes.
4. **Configuración real de PostgreSQL frente a `init_postgres.sql`:** `init_postgres.sql` declara `ALTER SYSTEM SET shared_buffers = '256MB'` y `work_mem = '64MB'`, pero en el volumen persistente `benchmark_postgres_data` `pg_settings` registró `shared_buffers = 16384` (128 MB) y `work_mem = 4096` (4 MB) porque `initdb` no se re-ejecuta sobre un volumen existente y `shared_buffers` requiere reinicio completo.
5. **Fallos puntuales de telemetría en Prometheus:** En 17 corridas de MongoDB `Q1` (incluyendo `Medium/Severe c=1, 10`), `cpu_usage_seconds` devolvió `0.0` en `*_details.jsonl`; tanto su throttling como su huella M3 se marcaron como no medidos (`—` / `nan`).
6. **Versiones e índices extra:** Se usó `mongo:latest` (`9.0.4`) y `postgres:16-alpine` (`16.15`) sin digest SHA-256; PostgreSQL incluye `idx_orders_order_id` y `idx_orders_gin` adicionales, y `idx_orders_timestamp` es B-Tree sobre texto. El B-Tree es sobre texto porque el cast `::timestamptz` sobre texto no es `IMMUTABLE` y no permite un índice funcional directo.
7. **Generador de carga en el mismo host y comparabilidad de RSS:** Los clientes Python (`c = 1, 10, 50`) corrieron en el mismo host Windows 11 / WSL2 que Docker; el RSS de WiredTiger y el de PostgreSQL miden distinta fracción de memoria.
8. **Alcance de repeticiones (`results/ALCANCE.txt`):** En la matriz principal se completaron **3 pasadas completas (`[1, 2, 3]`)** con **162 filas consolidadas**, ventana real de **90 s** y validación **`VÁLIDO`** sin pasadas parciales excluidas. La corrida suplementaria sin swap (§9) se reporta en archivo separado (`results/suplementaria_sin_swap.csv`, protocolo `60/300/60 s`).
9. **Evolución del ejecutor (`benchmark_runner.py`):** Una versión anterior de `benchmark_runner.py` (commits previos a `eb4c9d6`) registraba filas de OOM con valores fijos en lugar de mediciones. Fue reemplazada por detección real (`cgroup memory.events`, `pg_stat_database`), validada con `validate_csv.py`; todos los resultados de este reporte provienen del ejecutor corregido. El historial de git conserva ese cambio.

---

## 9. Corrida suplementaria sin swap

> **Conjunto de datos separado:** Esta sección reporta una corrida suplementaria almacenada aparte en `results/suplementaria_sin_swap.csv` y `results/suplementaria_sin_swap_details.jsonl` (validada como **`VÁLIDO`** por `validate_csv.py --measure 300`, **12 filas**, 4 celdas × 3 repeticiones), sin mezclarse con `results/measurements_consolidated.csv` (162 filas, ventana `90 s`). Se ejecutó con el **protocolo completo del playbook (`60 s warmup / 300 s medición / 60 s cooldown`, `QUERY_TIMEOUT_S = 120 s`)**.

### 9.1 Desactivación de swap y verificación (`docker inspect`)

En `docker-compose.yml`, para los servicios `mongo_severe` y `postgres_severe`, se agregó `memswap_limit: 1024m` igual al límite de memoria (`memory: 1024m`), lo cual desactiva el uso de swap en el cgroup del contenedor. La verificación previa a la corrida (`results/logs/docker_inspect_severe_sin_swap.txt`) confirmó valores idénticos en ambos contenedores:

- `/benchmark_mongo`: `Memory = 1073741824` bytes (1,024 MB), `MemorySwap = 1073741824` bytes, `NanoCpus = 1000000000` (1.0 CPU).
- `/benchmark_postgres`: `Memory = 1073741824` bytes (1,024 MB), `MemorySwap = 1073741824` bytes, `NanoCpus = 1000000000` (1.0 CPU).

### 9.2 Resultados por celda (mediana y mín–máx de 3 repeticiones, `PROFILE_C_SEVERE` sin swap)

| Motor | Query | Concurrencia | Estado (`3 reps`) | QPS mediana (mín–máx) | P50 ms mediana (mín–máx) | P95 ms mediana (mín–máx) | P99 ms mediana (mín–máx) | P99 fiable | Δ Throttling s mediana (mín–máx) | Max RSS MB mediana (mín–máx) | `spill_delta` | `oom_kill_delta` |
|---|---|---:|---|---|---|---|---|---|---|---|---|---|
| `mongodb` | `Q1` | `1` | `ok` (3/3) | `0.447` (`0.443–0.453`) | `2056.48` (`2025.39–2073.94`) | `3091.78` (`3042.99–3173.67`) | `3273.99` (`3193.51–3331.45`) | `Sí` (`n_ok=133–136`) | `60.04` (`56.77–62.59`) | `647.00` (`611.92–649.89`) | `0, 0, 0` | `0, 0, 0` |
| `mongodb` | `Q1` | `10` | `ok` (3/3) | `0.267` (`0.267–0.267`) | `39091.69` (`38899.42–39296.57`) | `41005.51` (`40502.97–41209.61`) | `41578.93` (`41121.82–42842.85`) | `No (P99≈max)` (`n_ok=80`) | `2854.91` (`2845.16–2886.15`) | `613.09` (`607.64–630.17`) | `0, 0, 0` | `0, 0, 0` |
| `postgresql` | `Q1` | `1` | `spill` (3/3) | `0.090` (`0.090–0.093`) | `11061.19` (`10564.02–11222.64`) | `12410.32` (`11347.45–12446.00`) | `12560.72` (`11451.19–12707.43`) | `No (P99≈max)` (`n_ok=27–28`) | `223.59` (`218.63–229.80`) | `79.70` (`79.51–79.71`) | `442, 429, 429` | `0, 0, 0` |
| `postgresql` | `Q1` | `10` | `timeout` (3/3) | `0.000` (`0.000–0.000`) | `—` | `—` | `—` | `—` (`n_ok=0`) | `3243.59` (`3186.85–3367.54`) | `422.36` (`422.29–423.29`) | `94, 84, 93` | `0, 0, 0` |

- **Nota sobre P99 y ventana de throttling:** Según `percentiles_reliable` en `results/suplementaria_sin_swap_details.jsonl`, las celdas con `< 100` consultas completadas (`mongodb Q1 c=10`: `80`; `postgresql Q1 c=1`: `27–28`) se marcan como **`No (P99≈max)`**. Además, los deltas de throttling de §9 usan ventana de `300 s` y los de la matriz principal ventana de `90 s`, por lo que **no son comparables directamente entre sí**.
- **Celdas del grupo (b) original (`mongodb Q2_nodisk` y `postgresql Q2_4MB`, `PROFILE_C_SEVERE` sin swap, `c=10`, 3 repeticiones):** **no ejecutada: tiempo** (el equipo estuvo suspendido de `15:09` a `17:59` y se superó el corte duro de `17:45`). Además, `Q2` con `LIMIT 1000` utiliza *top-N* en memoria (`275 kB` en PostgreSQL) y no estresa memoria, por lo que en la segunda corrida suplementaria (§9.4) se priorizó `c=50` de `Q1`.

### 9.3 Comparación frente a la matriz principal en M2 y KPI `oom_killed`

- **KPI `oom_kill_delta` (`0` en `c=1, 10`, pero `16, 22, 17` eventos en `PG Q1 c=50` sin swap):** En la corrida suplementaria 1 (`c=1, 10`), `oom_kill_delta` fue `0` porque `max_rss_mb` quedó por debajo de `1,024 MB` (`649.89 MB` en MongoDB; `423.29 MB` en PostgreSQL). Al elevar la concurrencia a `c=50` sin swap (§9.4), **PostgreSQL `Q1` alcanzó `962.66–962.85 MB` de RSS y registró eventos `oom_kill` en `cgroup memory.events` que mataron procesos de PostgreSQL (`oom_kill_delta = 16, 22, 17`, `status=oom`, con `restarts=0` —el contenedor no se reinició— y `588–763` conexiones cerradas por consulta)**, mientras MongoDB `Q1 c=50` se mantuvo en `669.31–724.13 MB` (`oom_kill_delta = 0`, `status=timeout`).
- **M2 (gestión de buffers y separación spill vs timeout vs OOM):** En PostgreSQL `Q1`, `work_mem = 4 MB` provoca volcado masivo a disco temporal en `c=1` (`spill_delta = 429–442`) y expiración por timeout en `c=10` (`n_timeout = 20`, `status=timeout`). En `c=50` sin swap, la suma de 50 sesiones concurrentes llevó el consumo residente al límite de `1,024 MB` y provocó eventos `oom_kill` en procesos de PostgreSQL (`588–763` conexiones cerradas por consulta, `status=oom`).
- **Recuperación de telemetría CFS en MongoDB `Severe Q1`:** A diferencia de la matriz principal (donde 17 corridas de MongoDB `Q1` registraron `cpu_usage_seconds = 0.0`), en las corridas suplementarias de `300 s` Prometheus reportó `cpu_usage_seconds > 0` (`288.239–300.486 s` en `c=1, 10` y `298.812–300.409 s` en `c=50`).

### 9.4 Corrida suplementaria 2: `c=50` sin swap (`results/suplementaria_sin_swap_c50.csv`)

Ejecutada en archivo separado (`6 filas`, 2 celdas × 3 repeticiones, `validate_csv.py --measure 300` = **`VÁLIDO`**) con `PROFILE_C_SEVERE` sin swap (`results/logs/docker_inspect_severe_sin_swap_c50.txt`, `Memory = MemorySwap = 1073741824` bytes) y protocolo `60/300/60 s`, `QUERY_TIMEOUT_S = 120 s`:

| Motor | Query | Concurrencia | Estado (`3 reps`) | QPS mediana (mín–máx) | P50 / P95 / P99 | P99 fiable | Δ Throttling s mediana (mín–máx) | Max RSS MB mediana (mín–máx) | `spill_delta` | `oom_kill_delta` | Conteo (`n_ok / n_timeout / n_error`) |
|---|---|---:|---|---|---|---|---|---|---|---|---|---|
| `postgresql` | `Q1` | `50` | `oom` (3/3) | `0.000` (`0.000–0.000`) | `—` | `—` | `4985.03` (`4974.53–5045.14`) | `962.77` (`962.66–962.85`) | `no medible (-3228, 0, 0; contadores reiniciados tras OOM)` | `16, 22, 17` | `0 / 0 / 588–763` |
| `mongodb` | `Q1` | `50` | `timeout` (3/3) | `0.000` (`0.000–0.000`) | `—` | `—` | `5524.60` (`5513.53–5542.54`) | `680.08` (`669.31–724.13`) | `0, 0, 0` | `0, 0, 0` | `0 / 100 / 0` |

- **Nota sobre `spill_delta` y `disk_spill` en `PG Q1 c=50`:** `spill_delta` (`-3228, 0, 0`) no es medible porque los contadores de `pg_stat_database` se reiniciaron tras el OOM; por ello, `disk_spill=False` en esas 3 filas del CSV no es confiable.
- **Conclusión directa de §9.4:** Con swap desactivado (`MemorySwap == Memory == 1,024 MB`) y `c=50` en `Q1`, **PostgreSQL registró eventos `oom_kill` en `cgroup memory.events` que mataron procesos de PostgreSQL (`oom_kill_delta = 16, 22, 17`, `restarts=0`, el contenedor no se reinició; `588–763` conexiones cerradas por consulta, `status=oom` en 3/3)** al alcanzar `962.77 MB` de RSS, mientras **MongoDB no sufrió OOM (`oom_kill_delta = 0`, `status=timeout` en 3/3)** al mantener su RSS en `669.31–724.13 MB`. No quedaron celdas pendientes en esta segunda corrida suplementaria.

### 9.5 Corrida suplementaria 3: `c=50` con swap (`PROFILE_C_SEVERE`, ventana `300 s`)

- **Estado:** **no ejecutada: tiempo / bloqueo al levantar contenedores.** Al intentar iniciar `PROFILE_C_SEVERE` con `docker-compose.swap.yml` (`memswap_limit: 2048m`), el arranque de Docker Compose quedó bloqueado sin crear los contenedores (`20:29–20:39`), dejando menos de 9 minutos antes del corte duro de las `20:48` (insuficiente para una repetición de `60/300/60 s`). Por ello, no se generaron `results/suplementaria_con_swap_c50.csv` ni el registro de cgroup, se mantiene el entregable de la Fase A y la comparación controlada con/sin swap en `300 s` queda como trabajo futuro.

---

## Conclusiones

1. **Rendimiento y escalado bajo contención (M1):** En agregaciones analíticas sin `LIMIT` (`Q1`), MongoDB `9.0.4` mostró menor latencia P99 que PostgreSQL `16.15` (`1,883.23 ms` vs `7,786.44 ms` en `Baseline c=1`; `3,046.29 ms` vs `11,395.58 ms` en `Severe c=1`) y sostuvo la carga en `Baseline c=50` (`75,279.56 ms`), mientras PostgreSQL `Q1 c=50` no completó consultas en `90 s`. En consultas *top-K* con `LIMIT 1000` (`Q2`), PostgreSQL `Q2_64MB c=1` alcanzó mayor *throughput* (`3.12 QPS` vs `1.88 QPS` de MongoDB `Q2_nodisk`), pero ambos motores sufrieron degradación severa al subir a `c=50`.
2. **Gestión de buffers, *spill* y OOM (M2):** El cuello de botella principal de PostgreSQL `Q1` con `work_mem = 4 MB` fue el volcado masivo a disco temporal (`external merge Disk: 247,720 kB`, `spill_delta > 0` en todas las celdas de PG `Q1`), eliminado en reposo al elevar `work_mem` a `512 MB` (`-25.1 %` de tiempo). En `Q2` (`LIMIT 1000`), ambos motores resolvieron *top-N* en memoria (`0` spills). Al desactivar swap en `Severe` (`memswap_limit: 1024m`, `300 s`, `c=50`), PostgreSQL `Q1` alcanzó `962.66–962.85 MB` RSS y registró eventos `oom_kill` en `cgroup memory.events` (`16, 22, 17` en `3/3`, `restarts=0`), mientras MongoDB terminó en `timeout` (`669.31–724.13 MB` RSS, `oom_kill_delta = 0`).
3. **Huella de CPU y memoria (M3):** En `Q1 Baseline c=1`, MongoDB consumió ~4.4× menos CPU por consulta que PostgreSQL (`1.78 s` vs `7.93 s`), mientras que en `Q2` la comparación depende de la normalización (`0.55–0.58 s/consulta` en MongoDB gracias al índice `IXSCAN` sobre `250,353` documentos frente a `0.92–0.96 s/consulta` en PostgreSQL con `Parallel Seq Scan` sobre `500,000` filas).

**Conclusión general de la práctica:** La práctica demuestra que, bajo contención de CPU y memoria con cgroups v2 sobre un mismo conjunto de `500,000` documentos JSON, **ningún motor domina en todos los escenarios y el cuello de botella depende del patrón de consulta y del dimensionamiento de memoria**. En agregaciones analíticas sin `LIMIT` (`Q1`), la arquitectura documental de MongoDB (`$unwind + $group` acotado por caché WiredTiger) escaló con menor latencia y menor costo de CPU, mientras PostgreSQL `JSONB` con `work_mem = 4 MB` sufrió volcados masivos a disco temporal (`spill`) y, al restringir la memoria sin swap en `Severe c=50`, alcanzó eventos `oom_kill` en procesos internos. En cambio, en consultas *top-K* acotadas (`Q2` con `LIMIT 1000`), PostgreSQL aprovechó `top-N heapsort` en memoria (`275 kB`) y superó en *throughput* a MongoDB en baja concurrencia, evidenciando que en despliegues en la nube resulta crítico combinar límites de concurrencia acordes a las vCPU asignadas con un ajuste explícito de `work_mem` y del aislamiento de memoria/swap.

---

## Anexo A. Respuestas a las preguntas del revisor (Diapositiva 11)

| Pregunta del revisor | Respuesta respaldada con evidencia del repositorio |
|---|---|
| **1. ¿El baseline es comparable?** | Sí. Mismo dataset `orders.json` (`500,000` docs, `seed=42`), mismas consultas Q1/Q2 (`payment.totals.final_total`) e idénticos límites cgroups v2 (`4 CPU / 4096 MB` verificados en `docker_limits_real`, §1–§2). |
| **2. ¿Las latencias son P50/P95/P99 o solo promedios?** | P50, P95 y P99 exactos sobre consultas completadas en Tabla 1 (`tabla_resultados_por_celda.md`); las celdas sin consultas completadas quedan como `—` y se reportan aparte en Tabla 2. |
| **3. ¿Hubo throttling CFS? ¿Cuántos segundos?** | Sí. Medido como delta por ventana de 90 s (Tabla 1 y Figura 2): desde `0.00 s` en Baseline `c=1` hasta `1,579.77 s` en MongoDB Severe `Q1 c=50` y `1,519.39 s` en PostgreSQL Severe `Q1 c=50`. |
| **4. ¿Spill a disco o OOM? ¿En qué perfil y concurrencia?** | Spill real detectado por `temp_files` (`spill_delta > 0` en `results_*_details.jsonl`) en **todas las celdas de PostgreSQL `Q1`** (Baseline `c=1,10,50`, Medium `c=1,10,50`, Severe `c=1,10,50`, Tabla 2); `0` spills en `Q2`; `oom_kill_delta = 0` en la matriz principal (`90 s`, sin métrica de uso de swap) y `0` en `Severe` sin swap `c=1, 10` (§9.2). En `Severe` sin swap `c=50` (§9.4), **PostgreSQL `Q1` registró eventos `oom_kill` en `cgroup memory.events` que mataron procesos internos (`oom_kill_delta = 16, 22, 17`, `restarts=0`, `588–763` conexiones cerradas, `status=oom`)**, mientras MongoDB terminó en `timeout` (`oom_kill_delta = 0`). |
| **5. ¿Cuántas repeticiones y cómo se resume?** | 3 repeticiones completas en la matriz principal (`pasadas 1, 2, 3`; 162 filas) y 3 repeticiones por celda en la corrida suplementaria (§9), resumidas mediante **mediana y mín–máx** en Tabla 1, Figura 1 y §9. |
| **6. ¿El plan de ejecución respalda el cuello de botella?** | Sí. `results/logs/pg_explain_q1.txt` muestra `external merge Disk: 247,720 kB` y sobreestimación de `16.5M` filas (resuelto en el exploratorio `pg_explain_q1_512MB_exploratorio.txt` con `quicksort`); `pg_explain_q2_4MB.txt` muestra `top-N heapsort (275 kB)` sin spill; `mongo_explain_q2.json` muestra `IXSCAN` sobre `250,353` docs (§5). |

---

## Anexo B. Comandos de reproducción

```powershell
# 1. Validar CSV consolidado
python validate_csv.py results/measurements_consolidated.csv --measure 90

# 2. Calcular huella M3
python compute_m3.py --csv results/measurements_consolidated.csv --details-glob "results/*_details.jsonl"

# 3. Regenerar tablas y figuras
python analysis/report_generator.py --input results/measurements_consolidated.csv --output-dir analysis/output
```

---

## Anexo C. Cumplimiento contra el playbook

| Requisito del playbook | Estado | Evidencia en el repositorio |
|---|---|---|
| **§8.1 — Repositorio de código reproducible** | **Cumple** | `docker-compose.yml`, `synthetic_data_generator.py`, `db_loader.py`, `benchmark_runner.py`, `queries/`, `run_pass.ps1`, `noche.ps1` |
| **§8.2 — CSV de 14 columnas exactas** | **Cumple** | `measurements_consolidated.csv` (162 filas, `--measure 90`: `VÁLIDO`), `suplementaria_sin_swap.csv` (12 filas, `--measure 300`: `VÁLIDO`), `suplementaria_sin_swap_c50.csv` (6 filas, `--measure 300`: `VÁLIDO`); `suplementaria_con_swap_c50.csv` no ejecutada (§9.5). El playbook define los estados `ok`/`spill`/`oom`/`error`; el runner además emite `timeout`. `query_id` incluye las variantes de Q2 (`Q2_disk`, `Q2_nodisk`, `Q2_4MB`, `Q2_64MB`). |
| **§8.3 — Reporte con 7 secciones en orden** | **Cumple** | `reporte/243687_AliciaJacqueline_ReportePractica.md` y PDF entregado en Classroom (excluido de `main`) (§1–§7 + §8–§9 + Anexos A–D) |
| **Protocolo `60/300/60 s`** | **Parcial** | Matriz principal con `20/90/20 s`; protocolo completo `60/300/60 s` aplicado en las corridas suplementarias §9 (`suplementaria_sin_swap.csv` y `suplementaria_sin_swap_c50.csv`) |
| **Swap / `mem_swappiness: 0`** | **Parcial** | `mem_swappiness` no aplica en cgroups v2. El `docker-compose.yml` actual deshabilita swap en `Severe` (`memswap_limit: 1024m`, commit del 6-dic 15:02), condición usada en §9 (`docker_inspect_severe_sin_swap*.txt`); la matriz principal de `Severe` se midió con el swap por defecto de Docker/WSL2 (reproducible con `docker-compose.swap.yml`), `MemorySwap` de `Medium` no se verificó con `docker inspect`, y la corrida `c=50` con swap no se ejecutó (§9.5). |
| **Índices exactos** | **Parcial** | `queries/` idénticas al runner; PostgreSQL incluye índices extra `idx_orders_order_id` e `idx_orders_gin` (`init_postgres.sql`, §8) |
| **Versión PostgreSQL / imágenes fijadas** | **Parcial** | `postgres:16-alpine` (`16.15`) y `mongo:latest` (`9.0.4`) sin digest SHA-256; `shared_buffers = 128 MB` / `work_mem = 4 MB` en `pg_settings` (§1.3 y §8) |
| **KPIs (M1, M2, M3, throttling, RSS, spill, OOM)** | **Parcial** | Completos en matriz principal salvo 17 corridas MongoDB `Q1` con `cpu_usage_seconds = 0.0` (excluidas); recuperados en §9 (`300 s`) |
| **Diap. 5 — Perfil, límites Docker, versión, spill/OOM** | **Cumple** | `results/*_details.jsonl`, `results/logs/docker_inspect_limits.txt`, `docker_inspect_severe_sin_swap*.txt`, `spill_oom_evidence.log` |
| **Diap. 7 — Variantes Q2 (`allowDiskUse` y `work_mem`)** | **Cumple** | `Q2_disk`, `Q2_nodisk`, `Q2_4MB`, `Q2_64MB` en matriz principal (Tablas 1–3) |
| **Diap. 10 — Evidencia (CSV + logs + reporte)** | **Cumple** | CSVs validados, `*_details.jsonl`, `results/logs/*` y PDF entregado en Classroom (excluido de `main`) |
| **Diap. 11 — 6 preguntas del revisor** | **Cumple** | Anexo A del reporte con enlaces a Tablas 1–3, Figuras 1–5, §9 y `results/logs/*` |
| **Diap. 13 — Celda piloto validada** | **Cumple** | `results/piloto.csv` (`VÁLIDO`, `--measure 30`) y `results/piloto_details.jsonl` |

---

## Anexo D. Historial de revisiones

1. **Ejecutor corregido (`benchmark_runner.py` v2):** detección real de OOM y *spill* (`cgroup memory.events`, `pg_stat_database`), sin valores fijos.
2. **Matriz principal re-ejecutada:** 3 pasadas completas (`162` filas) consolidadas y validadas con `validate_csv.py --measure 90`.
3. **Evidencia agregada:** `*_details.jsonl`, planes de ejecución (`explain` / `EXPLAIN ANALYZE`), `docker inspect`, piloto (`piloto.csv`) y `spill_oom_evidence.log`.
4. **Corridas suplementarias (`60/300/60 s`):** sin swap `c=1, 10` (`12` filas) y `c=50` (`6` filas, `oom` en PostgreSQL); con swap `c=50` no ejecutada por bloqueo al levantar contenedores (§9.5).
5. **Corrección sobre swap y `spill_delta`:** afirmaciones ajustadas a lo respaldado por los datos (`spill_delta` de PG `c=50` marcado como no medible tras OOM).
6. **Documentación y cumplimiento:** agregados Resumen ejecutivo, Anexo C de cumplimiento y este historial.

Versión final: etiqueta `v1.0-entrega` del repositorio.
