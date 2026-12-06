# Medición de métricas en bases documentales: MongoDB frente a PostgreSQL JSONB bajo contención

**Alumna:** Alicia Jacqueline Ocaña Ozuna  
**Matrícula:** 243687  
**Grupo:** IT2iD 7.º A  
**Materia:** Bases de Datos en la Nube  
**Institución:** Universidad Politécnica de Chiapas  
**Fecha:** 6 de diciembre de 2026  

---

## Índice

- [1. Especificaciones del host y del entorno Docker](#1-especificaciones-del-host-y-del-entorno-docker)
- [2. Método de medición y verificación del baseline](#2-método-de-medición-y-verificación-del-baseline)
- [3. Resultados consolidados](#3-resultados-consolidados)
- [4. Análisis gráfico](#4-análisis-gráfico)
- [5. Planes de ejecución](#5-planes-de-ejecución)
- [6. Interpretación y respuesta a M1, M2 y M3](#6-interpretación-y-respuesta-a-m1-m2-y-m3)
- [7. Recomendaciones técnicas para despliegues documentales en la nube](#7-recomendaciones-técnicas-para-despliegues-documentales-en-la-nube)
- [8. Limitaciones y desviaciones](#8-limitaciones-y-desviaciones)
- [Anexo A. Respuestas a las preguntas del revisor (Diapositiva 11)](#anexo-a-respuestas-a-las-preguntas-del-revisor-diapositiva-11)
- [Anexo B. Comandos de reproducción](#anexo-b-comandos-de-reproducción)

---

## 1. Especificaciones del host y del entorno Docker

### 1.1 Entorno del host y telemetría

| Componente | Especificación verificada | Rol en el experimento |
|---|---|---|
| Sistema operativo host | Windows 11 + WSL2 | Anfitrión de contenedores y generador de carga |
| Hardware del host | 20 hilos lógicos de CPU · 15.71 GB RAM física | Recursos físicos compartidos del host |
| Runtime de contenedores | Docker Engine con **cgroups v2** y Docker Compose v2 | Aislamiento de CPU (`NanoCpus`) y RAM (`Memory`) |
| Telemetría | cAdvisor + Node Exporter + Prometheus (`scrape_interval: 1s`) | Captura de `container_cpu_cfs_throttled_seconds_total`, `container_cpu_usage_seconds_total` y `container_memory_rss` |

### 1.2 Perfiles de recursos (`docker-compose.yml`, verificados vía `docker inspect`)

| ID | Nombre | CPUs (`NanoCpus`) | Memoria (`Memory`) | `mem_swappiness` |
|---|---|---|---|---|
| `PROFILE_A_BASELINE` | Sin contención (Baseline) | `4.0` | `4096 MB` | No aplicable en cgroups v2 (ver §2) |
| `PROFILE_B_MEDIUM` | Contención media | `2.0` | `2048 MB` | No aplicable en cgroups v2 (ver §2) |
| `PROFILE_C_SEVERE` | Contención severa | `1.0` | `1024 MB` | No aplicable en cgroups v2 (ver §2) |

### 1.3 Motores y configuración real (`*_details.jsonl`)

| Motor | Imagen / Versión verificada | Configuración observada (`settings`) | Modelo e indexación |
|---|---|---|---|
| **MongoDB** | `mongo:latest` (`9.0.4`, WiredTiger, sin sharding) | `wt_cache_max_bytes = 1,610,612,736` (1,536 MB en Baseline; escala según RAM del perfil) | Colección `orders`; índices simples en `timestamp` y `order_id` |
| **PostgreSQL** | `postgres:16-alpine` (`16.15`) | `shared_buffers = 16384` (128 MB), `work_mem = 4096` (4 MB en Q1; `4MB`/`64MB` por sesión en Q2), `max_parallel_workers_per_gather = 2`, `max_connections = 100` | Tabla `orders(id UUID PK, data JSONB NOT NULL)`; índices `idx_orders_timestamp`, `idx_orders_order_id` y `idx_orders_gin` (GIN) |

---

## 2. Método de medición y verificación del baseline

- **Dataset y verificación previa:** Ambos motores fueron cargados con el mismo archivo `orders.json` (**500,000 documentos JSON** generados con `synthetic_data_generator.py --seed 42`, 3 niveles de anidamiento, promedio 3 ítems). Antes de cada corrida, `benchmark_runner.py` verificó `docs == 500000` y los límites reales del contenedor con `docker inspect`.
- **Celda piloto (Diapositiva 13):** Antes de la matriz completa se validó la celda piloto (`postgresql`, `PROFILE_A_BASELINE`, `Q1`, `c=1`, `run=1`, ventana `10s / 30s / 10s`), obteniendo `n_ok=4`, `throughput_qps=0.133`, `latency_p50_ms=7036.04 ms`, `latency_p95_ms=9258.47 ms`, `latency_p99_ms=9506.63 ms`, `cpu_throttled_seconds=0.0 s`, `max_rss_mb=77.53 MB`, `spill_delta=78`, `cpu_usage_seconds=36.222 s`, `status=spill`, validada como **`VÁLIDO`** por `validate_csv.py --measure 30`.
- **Ventanas de ejecución y timeout por consulta:** Frente al protocolo ideal del playbook (`60s warmup / 300s medición / 60s cooldown`), las 3 pasadas completas se ejecutaron con ventanas acotadas (`20s warmup / 90s medición / 20s cooldown`) y `QUERY_TIMEOUT_S = 120s` por consulta individual. Las corridas donde 0 consultas completaron dentro de la ventana de 90 s se registraron con métricas de latencia vacías (`status=error`, tasa de fallo aparte) y nunca con ceros ni centinelas.
- **Flush de caché (`cache_flush_ok`):** Previo a cada corrida se ejecutó `sync; echo 3 > /proc/sys/vm/drop_caches` dentro del contenedor (`docker exec`); `cache_flush_ok` en `*_details.jsonl` registró `true` en el kernel Linux compartido de WSL2.
- **`mem_swappiness` en cgroups v2:** La directiva `mem_swappiness` de cgroups v1 no existe en Docker bajo cgroups v2; el control de memoria se aplicó mediante el límite duro `Memory` de cgroups v2.
- **Esquema real de Q2 (`payment.totals.final_total`):** El playbook abrevia el campo como `payment.final_total`, mientras que la ruta real en `orders.json`, `queries/` y `benchmark_runner.py` es `payment.totals.final_total` (idéntica en ambos motores).
- **Resumen estadístico:** Cada celda (`motor × perfil × query_id × concurrencia`) se resume con **mediana** y rango **mín–máx** de las 3 repeticiones. Los fallos se excluyen de latencias y se reportan aparte.

---

## 3. Resultados consolidados

Las 3 pasadas completas (`[1, 2, 3]`) consolidan **162 filas** (54 celdas × 3 repeticiones, `validate_csv.py --measure 90` = **`VÁLIDO`**: `119 ok`, `13 spill`, `30 error`). Las celdas marcadas con `—` no completaron consultas dentro de la ventana de 90 s; las celdas con `P99 fiable = No (P99≈max)` tuvieron `< 100` consultas completadas en total.

### Tabla 1. Resultados por celda (mediana y mín–máx de las 3 repeticiones)

| Motor      | Perfil             | Query     |   Conc |   Runs |   OK/Spill | QPS med (min-max)   | P50 ms med (min-max)            | P95 ms med (min-max)            | P99 ms med (min-max)            | Δ Throttling s med        | Max RSS MB med            | P99 fiable   |
|:-----------|:-------------------|:----------|-------:|-------:|-----------:|:--------------------|:--------------------------------|:--------------------------------|:--------------------------------|:--------------------------|:--------------------------|:-------------|
| mongodb    | PROFILE_A_BASELINE | Q1        |      1 |      3 |          3 | 0.58 (0.58–0.59)    | 1696.86 (1690.94–1699.65)       | 1823.60 (1812.94–1834.74)       | 1883.23 (1861.43–1899.59)       | 0.00 (0.00–0.00)          | 910.15 (906.19–910.75)    | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q1        |     10 |      3 |          3 | 0.89 (0.89–0.89)    | 12014.39 (11152.99–12173.37)    | 12974.39 (12322.46–13028.31)    | 13267.34 (12463.78–13270.60)    | 563.91 (0.00–687.00)      | 979.12 (975.67–993.53)    | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q1        |     50 |      3 |          3 | 0.56 (0.56–0.56)    | 69066.83 (65744.68–73906.96)    | 74709.83 (71495.52–79631.96)    | 75279.56 (75194.07–80554.84)    | 1414.21 (1401.53–1427.13) | 1139.66 (1132.37–1146.71) | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q2_disk   |      1 |      3 |          3 | 1.80 (1.80–1.81)    | 539.19 (538.78–541.82)          | 685.07 (661.51–711.62)          | 786.87 (786.39–815.19)          | 0.00 (0.00–0.00)          | 1144.02 (995.86–1156.00)  | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q2_disk   |     10 |      3 |          3 | 2.99 (2.90–3.00)    | 3298.92 (3272.47–3406.14)       | 3790.55 (3709.49–3883.39)       | 3979.79 (3815.97–3998.69)       | 565.01 (564.10–567.67)    | 1152.96 (1152.56–1158.17) | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q2_disk   |     50 |      3 |          3 | 2.38 (2.31–2.39)    | 20478.46 (19544.64–20552.59)    | 27292.87 (26190.37–27537.54)    | 29665.11 (28163.93–30743.00)    | 1404.48 (1387.59–1432.43) | 1142.91 (1142.58–1143.14) | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk |      1 |      3 |          3 | 1.88 (1.87–1.91)    | 519.36 (511.78–527.05)          | 634.19 (630.57–671.55)          | 723.10 (722.50–763.82)          | 0.00 (0.00–0.00)          | 1153.52 (1148.32–1156.00) | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk |     10 |      3 |          3 | 2.98 (2.97–3.06)    | 3315.00 (3211.68–3350.52)       | 3705.09 (3617.73–3727.00)       | 3847.34 (3815.96–3934.45)       | 559.26 (556.58–564.95)    | 1160.04 (1151.91–1162.93) | Sí           |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk |     50 |      3 |          3 | 2.40 (2.32–2.59)    | 20144.98 (19094.21–20407.57)    | 26335.38 (24300.04–27724.36)    | 28183.50 (26913.01–30940.99)    | 1428.19 (1402.32–1444.00) | 1142.38 (1140.64–1143.97) | Sí           |
| mongodb    | PROFILE_B_MEDIUM   | Q1        |      1 |      3 |          3 | 0.52 (0.51–0.54)    | 1909.98 (1856.42–1923.36)       | 2009.83 (1978.16–2126.70)       | 2060.36 (2052.47–2191.13)       | 0.00 (0.00–0.00)          | 786.88 (651.47–801.02)    | Sí           |
| mongodb    | PROFILE_B_MEDIUM   | Q1        |     10 |      3 |          3 | 0.44 (0.44–0.44)    | 22400.03 (22198.59–22449.88)    | 23902.74 (23509.23–24789.52)    | 24125.35 (23651.91–24850.38)    | 0.00 (0.00–0.00)          | 813.16 (812.84–819.03)    | Sí           |
| mongodb    | PROFILE_B_MEDIUM   | Q1        |     50 |      3 |          0 | —                   | —                               | —                               | —                               | 1534.62 (1530.06–1543.86) | 908.17 (901.60–910.91)    | No (P99≈max) |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk   |      1 |      3 |          3 | 0.31 (0.30–0.31)    | 3243.15 (3174.30–3253.43)       | 3528.71 (3330.73–3764.57)       | 3761.71 (3516.96–3970.93)       | 0.90 (0.79–1.36)          | 962.39 (914.15–968.64)    | No (P99≈max) |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk   |     10 |      3 |          3 | 0.56 (0.44–0.56)    | 19884.97 (18908.40–20615.28)    | 21217.26 (19708.16–21625.46)    | 21276.94 (19728.01–21649.14)    | 579.91 (558.11–585.05)    | 958.04 (920.72–962.57)    | Sí           |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk   |     50 |      3 |          1 | 0.56 (0.56–0.56)    | 55699.83 (55699.83–55699.83)    | 55757.98 (55757.98–55757.98)    | 55768.42 (55768.42–55768.42)    | 1446.87 (1378.28–1482.52) | 1003.62 (979.32–1007.82)  | No (P99≈max) |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk |      1 |      3 |          3 | 0.30 (0.29–0.32)    | 3292.48 (3074.05–3298.55)       | 3455.67 (3304.75–3988.72)       | 3496.56 (3453.25–4592.19)       | 1.00 (0.92–1.10)          | 892.26 (872.84–896.14)    | No (P99≈max) |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk |     10 |      3 |          3 | 0.44 (0.44–0.44)    | 20120.71 (19541.04–20257.43)    | 20809.37 (20442.42–22058.42)    | 20821.12 (20445.15–22068.60)    | 593.15 (586.77–600.58)    | 939.16 (937.82–950.06)    | Sí           |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk |     50 |      3 |          1 | 1.11 (1.11–1.11)    | 54841.88 (54841.88–54841.88)    | 58345.80 (58345.80–58345.80)    | 58359.82 (58359.82–58359.82)    | 1409.29 (1276.17–3585.72) | 995.51 (977.66–1010.31)   | Sí           |
| mongodb    | PROFILE_C_SEVERE   | Q1        |      1 |      3 |          3 | 0.46 (0.44–0.46)    | 2005.21 (2004.38–2112.04)       | 2873.40 (2860.78–2971.81)       | 3046.29 (3033.06–3059.53)       | 0.00 (0.00–0.00)          | 569.73 (557.94–575.59)    | Sí           |
| mongodb    | PROFILE_C_SEVERE   | Q1        |     10 |      3 |          3 | 0.22 (0.22–0.22)    | 41286.98 (40821.04–42925.59)    | 43736.21 (43233.90–44073.92)    | 44074.71 (43844.41–44346.54)    | 0.00 (0.00–0.00)          | 572.46 (568.84–580.95)    | No (P99≈max) |
| mongodb    | PROFILE_C_SEVERE   | Q1        |     50 |      3 |          0 | —                   | —                               | —                               | —                               | 1583.90 (1574.48–1585.06) | 689.94 (639.60–690.12)    | No (P99≈max) |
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

### Tabla 2. Tasa de fallos, eventos de spill y OOM por celda

| Motor      | Perfil             | Query     |   Conc |   Runs |   ok |   spill |   oom |   timeout |   error |   Tasa fallo (%) |   spill_delta sum |   oom_kill_delta sum |
|:-----------|:-------------------|:----------|-------:|-------:|-----:|--------:|------:|----------:|--------:|-----------------:|------------------:|---------------------:|
| mongodb    | PROFILE_A_BASELINE | Q1        |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q1        |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q1        |     50 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q2_disk   |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q2_disk   |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q2_disk   |     50 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk |     50 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q1        |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q1        |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q1        |     50 |      3 |    0 |       0 |     0 |         0 |       3 |            100   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk   |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk   |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk   |     50 |      3 |    1 |       0 |     0 |         0 |       2 |             66.7 |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk |     50 |      3 |    1 |       0 |     0 |         0 |       2 |             66.7 |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q1        |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q1        |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q1        |     50 |      3 |    0 |       0 |     0 |         0 |       3 |            100   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk   |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk   |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk   |     50 |      3 |    0 |       0 |     0 |         0 |       3 |            100   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk |     50 |      3 |    0 |       0 |     0 |         0 |       3 |            100   |                 0 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q1        |      1 |      3 |    0 |       3 |     0 |         0 |       0 |              0   |               754 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q1        |     10 |      3 |    0 |       3 |     0 |         0 |       0 |              0   |               702 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q1        |     50 |      3 |    0 |       0 |     0 |         0 |       3 |            100   |               171 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q2_4MB    |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q2_4MB    |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q2_4MB    |     50 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q2_64MB   |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q2_64MB   |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_A_BASELINE | Q2_64MB   |     50 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q1        |      1 |      3 |    0 |       3 |     0 |         0 |       0 |              0   |               689 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q1        |     10 |      3 |    0 |       1 |     0 |         0 |       2 |             66.7 |               357 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q1        |     50 |      3 |    0 |       0 |     0 |         0 |       3 |            100   |               171 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB    |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB    |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB    |     50 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB   |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB   |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB   |     50 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q1        |      1 |      3 |    0 |       3 |     0 |         0 |       0 |              0   |               416 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q1        |     10 |      3 |    0 |       0 |     0 |         0 |       3 |            100   |                94 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q1        |     50 |      3 |    0 |       0 |     0 |         0 |       3 |            100   |               171 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB    |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB    |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB    |     50 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB   |      1 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB   |     10 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB   |     50 |      3 |    3 |       0 |     0 |         0 |       0 |              0   |                 0 |                    0 |

---

## 4. Análisis gráfico

![Figura 1: Latencia P99 vs Concurrencia](../analysis/output/01_p99_vs_concurrency.png)  
**Figura 1.** Latencia P99 (mediana y rango mín–máx en ms) frente a la concurrencia (`c = 1, 10, 50`) por perfil, calculada únicamente sobre corridas con consultas completadas. Las celdas sin consultas completadas (`mongodb` Medium/Severe `Q1 c=50`, Severe `Q2 c=50`; `postgresql` Baseline/Medium/Severe `Q1 c=50`, Severe `Q1 c=10`) quedan excluidas de la curva y se reportan en la Tabla 2.

![Figura 2: CPU Throttling vs QPS](../analysis/output/02_throttling_vs_qps.png)  
**Figura 2.** Delta de CPU throttled (`cpu_throttled_seconds` medido en la ventana de 90 s) frente a `throughput_qps`. Se observa que bajo `c = 10` y `c = 50` el throttling crece de forma marcada al reducir CPUs de `4.0` a `1.0`.

![Figura 3: Curva de Memoria RSS Máxima](../analysis/output/03_rss_memory_curve.png)  
**Figura 3.** Curva de memoria residente máxima (`max_rss_mb`, mediana en MB) frente a la concurrencia (`c = 1, 10, 50`) para Q1 y Q2. En PostgreSQL el RSS crece linealmente con el número de procesos *backend* concurrentes (`~78 MB` en `c=1` hasta `~1,378 MB` en `Q1 c=50`), mientras MongoDB mantiene una huella acotada por la caché WiredTiger.

![Figura 4: Heatmap de Latencia P95](../analysis/output/04_heatmap_p95_latency.png)  
**Figura 4.** Mapa de calor de la mediana de latencia P95 (ms) desglosado por `perfil × concurrencia` (sin promediar concurrencias ni mezclar fallos). Los espacios en blanco corresponden a celdas con 100 % de fallo en la ventana de 90 s (`postgresql` `Q1 c=50` en los 3 perfiles y `c=10` en Severe; `mongodb` `Q1 c=50` en Medium/Severe y `Q2 c=50` en Severe).

![Figura 5: Tasa de eventos spill / oom / timeout / error](../analysis/output/05_disk_spill_detection.png)  
**Figura 5.** Porcentaje de corridas por escenario (`perfil × concurrencia`) con `status` distinto de `ok` (`spill`, `oom`, `timeout`, `error`). En PostgreSQL `Q1` concentra tanto el `spill` real (`c=1, 10`) como la saturación de ventana (`c=50`), mientras que en `Q2` todas las corridas terminaron `ok`.

---

## 5. Planes de ejecución

Planes capturados en reposo con `benchmark_runner.py` (`--explain-dir results/logs`) sobre los 500,000 documentos reales:

### 5.1 MongoDB `9.0.4` — `explain("executionStats")` (`results/logs/mongo_explain_q1.json` y `q2.json`)

- **Q1 (`mongo_explain_q1.json`):**
  - `$cursor` (`COLLSCAN`): `nReturned = 500,000`, `executionTimeMillisEstimate = 2,057 ms`.
  - `$unwind` (`"$items"`): `nReturned = 1,509,936`, `executionTimeMillisEstimate = 2,275 ms`.
  - `$match` (`items.price > 50`): `nReturned = 1,373,334`, `executionTimeMillisEstimate = 2,701 ms`.
  - `$group` (100 grupos `country × category`): `nReturned = 100`, `executionTimeMillisEstimate = 3,454 ms`.
- **Q2 (`mongo_explain_q2.json`):**
  - Usa índice sobre `timestamp >= '2026-01-01T00:00:00Z'` (`IXSCAN` + filtro `payment.status = 'completed'`), examinando `totalKeysExamined = 250,353` y `totalDocsExamined = 250,353` para devolver `nReturned = 1,000` en `executionTimeMillis = 569 ms`.

### 5.2 PostgreSQL `16.15` — `EXPLAIN (ANALYZE, BUFFERS)` (`results/logs/pg_explain_q1.txt`, `q2_4MB.txt`, `q2_64MB.txt`)

- **Q1 (`pg_explain_q1.txt`, `Execution Time = 6,502.725 ms`):**
  - Ejecuta `Parallel Seq Scan on orders` (2 workers, `shared read=103,823`), seguido de `Sort` por `country` con **`Sort Method: external merge Disk: 247,720 kB`** (Worker 0: `259,368 kB`, Worker 1: `262,424 kB`), `Nested Loop` con `Function Scan on jsonb_array_elements` (`500,000` loops, `1,373,334` filas reales), `Incremental Sort` (`external merge Average Disk: 31,671 kB`, `Peak Disk: 31,736 kB`) y `GroupAggregate` (`100` filas, `Buffers: shared hit=114 read=103823, temp read=231791 written=232077`).
  - **Causa del cuello de botella en el planificador:** El planificador estima `16,503,927` filas intermedias frente a `1,373,334` reales (~12× sobreestimación por la cardinalidad por defecto de `jsonb_array_elements`) y solo `100` grupos finales. Con `work_mem = 4MB`, esa estimación empuja al planificador hacia `Sort + GroupAggregate` con volcado masivo a disco temporal (`~232,077` bloques escritos) en lugar de un `HashAggregate` en memoria.
- **Q2 (`pg_explain_q2_4MB.txt` y `pg_explain_q2_64MB.txt`):**
  - `Execution Time`: `460.539 ms` (`work_mem = 4MB`) y `304.447 ms` (`work_mem = 64MB`).
  - Ambos usan `Parallel Seq Scan on orders` (`shared read=103,727` / `103,631`) + `Sort` (`Sort Method: top-N heapsort Memory: 275kB`, workers `271–275 kB`) + `Gather Merge` + `Limit (1000 rows)`.
  - **Explicación:** Al empujar `LIMIT 1000`, `top-N heapsort` requiere apenas `275 kB` (< `4 MB`), por lo que **ni `Q2_4MB` ni `Q2_64MB` derraman a disco** (`temp_files = 0` en todas las corridas). No se utiliza `idx_orders_timestamp` porque el índice B-Tree está definido sobre texto `(data->>'timestamp')` mientras Q2 castea `::timestamptz`, además de la baja selectividad (~50 % de la tabla).

---

## 6. Interpretación y respuesta a M1, M2 y M3

### M1. Cambio de latencia P95 y P99 al limitar CPU y memoria
- **MongoDB Q1 (`c=1`):** La mediana de P99 aumenta de `1,883.23 ms` (Baseline, 4 CPU) a `2,060.36 ms` (Medium, 2 CPU, +9.4 %) y a `3,046.29 ms` (Severe, 1 CPU, +61.8 %). En `c=10`, P99 sube de `13,267.34 ms` (Baseline) a `24,125.35 ms` (Medium) y `44,074.71 ms` (Severe). En `c=50`, Baseline completa con P99 mediana `75,279.56 ms`, pero Medium y Severe alcanzan **100 % de fallo** (0 consultas completadas en la ventana de 90 s).
- **PostgreSQL Q1 (`c=1`):** La mediana de P99 sube de `7,786.44 ms` (Baseline) a `7,457.83 ms` (Medium) y a `11,395.58 ms` (Severe, +46.4 % frente a Baseline), aunque estas celdas tienen `< 100` consultas completadas (`P99 ≈ máximo`). En `c=10` pasa a `83,040.54 ms` en Baseline, falla 66.7 % en Medium (`109,747.39 ms` en la única repetición completada) y 100 % en Severe. En `c=50` falla 100 % en los 3 perfiles.
- **Q2 (`c=1` vs `c=50`):** En `Q2_64MB` de PostgreSQL, P99 pasa de `425.45 ms` (Baseline `c=1`) a `38,874.99 ms` (Baseline `c=50`), `62,232.78 ms` (Medium `c=50`) y `83,849.69 ms` (Severe `c=50`). En MongoDB `Q2_disk`, P99 pasa de `786.87 ms` (Baseline `c=1`) a `29,665.11 ms` (Baseline `c=50`), `55,768.42 ms` (Medium `c=50`, 66.7 % fallo) y 100 % de fallo en Severe `c=50`.

### M2. Gestión de buffers antes de volcar a disco o fallar por OOM
- **PostgreSQL Q1 vs Q2:** En `Q1`, el `spill_delta` real (`pg_stat_database.temp_files`) fue positivo en **todas las corridas** (`754` archivos temporales acumulados en Baseline `c=1`, `702` en Baseline `c=10`, `689` en Medium `c=1`, `416` en Severe `c=1`), respaldado por el `external merge Disk` de `pg_explain_q1.txt`. En cambio, en `Q2_4MB` y `Q2_64MB` `spill_delta = 0` en las 54 corridas porque `top-N heapsort` (275 kB) cabe dentro de `4 MB`.
- **MongoDB Q2 (`allowDiskUse: false` vs `true`):** Con `LIMIT 1000` inmediatamente después de `$sort`, MongoDB aplica optimización *top-K* en memoria (`spill_delta = 0`, `n_memlimit = 0` en todas las corridas). Bajo `Severe c=50`, ambas variantes fallaron al 100 % por saturación de ventana (>90 s por consulta), no por límite de 100 MB de `$sort`.
- **Eventos OOM:** `oom_kill_delta` del cgroup y `docker inspect OOMKilled` fueron `0` en todas las corridas; la degradación extrema bajo `c=50` se manifestó como saturación de ventana (`status=error`, `n_ok=0`) y alto throttling CFS (`1,004–1,585 s` acumulados entre hilos/procesos). En el host WSL2, Node Exporter mantuvo disponibilidad de memoria del host durante las corridas, confirmando que el cuello de botella provino del límite de cgroups por contenedor.

### M3. Huella de CPU y memoria por cada 1,000 documentos procesados

Calculada en `compute_m3.py` a partir de `container_cpu_usage_seconds_total` (delta real de Prometheus) dividido entre `(n_ok × docs_escaneados / 1,000)` —usando `500,000` docs en Q1 y PG Q2 (`Seq Scan`), y `250,353` docs en MongoDB Q2 (`IXSCAN`, origen: `results/logs/mongo_explain_q2.json` `totalDocsExamined`)— y `max_rss_mb` en `c=1`. *Nota: en `mongodb` Medium/Severe Q1, `container_cpu_usage_seconds_total` devolvió `0.0` en `*_details.jsonl` y quedó excluido (`nan`). Además, el RSS de MongoDB (WiredTiger anónimo) y PostgreSQL (`shared_buffers`/page cache) no son directamente comparables.*

### Tabla 3. Huella M3 por celda (`analysis/output/m3_huella.md`)

| engine     | profile            | query_id   |   concurrency |   runs |   n_ok_med |   docs_per_query |   cpu_s_1k_med |   cpu_s_1k_min |   cpu_s_1k_max |   rss_1k_c1_med |
|:-----------|:-------------------|:-----------|--------------:|-------:|-----------:|-----------------:|---------------:|---------------:|---------------:|----------------:|
| mongodb    | PROFILE_A_BASELINE | Q1         |             1 |      3 |         52 |           500000 |         0.0036 |         0.0036 |         0.0036 |          1.8203 |
| mongodb    | PROFILE_A_BASELINE | Q1         |            10 |      3 |         80 |           500000 |         0.0113 |         0.009  |         0.0137 |        nan      |
| mongodb    | PROFILE_A_BASELINE | Q1         |            50 |      3 |         50 |           500000 |         0.0144 |         0.0143 |         0.0145 |        nan      |
| mongodb    | PROFILE_A_BASELINE | Q2_disk    |             1 |      3 |        162 |           250353 |         0.0023 |         0.0023 |         0.0023 |          4.5696 |
| mongodb    | PROFILE_A_BASELINE | Q2_disk    |            10 |      3 |        269 |           250353 |         0.0054 |         0.0053 |         0.0055 |        nan      |
| mongodb    | PROFILE_A_BASELINE | Q2_disk    |            50 |      3 |        214 |           250353 |         0.0067 |         0.0066 |         0.0069 |        nan      |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk  |             1 |      3 |        169 |           250353 |         0.0022 |         0.0022 |         0.0022 |          4.6076 |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk  |            10 |      3 |        268 |           250353 |         0.0053 |         0.0052 |         0.0054 |        nan      |
| mongodb    | PROFILE_A_BASELINE | Q2_nodisk  |            50 |      3 |        216 |           250353 |         0.0067 |         0.0062 |         0.0069 |        nan      |
| mongodb    | PROFILE_B_MEDIUM   | Q1         |             1 |      3 |         47 |           500000 |       nan      |       nan      |       nan      |          1.5738 |
| mongodb    | PROFILE_B_MEDIUM   | Q1         |            10 |      3 |         40 |           500000 |       nan      |       nan      |       nan      |        nan      |
| mongodb    | PROFILE_B_MEDIUM   | Q1         |            50 |      3 |          0 |           500000 |       nan      |       nan      |       nan      |        nan      |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk    |             1 |      3 |         28 |           250353 |         0.014  |         0.0138 |         0.0144 |          3.8441 |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk    |            10 |      3 |         50 |           250353 |         0.0146 |         0.0145 |         0.0178 |        nan      |
| mongodb    | PROFILE_B_MEDIUM   | Q2_disk    |            50 |      3 |          0 |           250353 |         0.0143 |         0.0143 |         0.0143 |        nan      |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk  |             1 |      3 |         27 |           250353 |         0.0142 |         0.0135 |         0.0152 |          3.564  |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk  |            10 |      3 |         40 |           250353 |         0.0181 |         0.018  |         0.0183 |        nan      |
| mongodb    | PROFILE_B_MEDIUM   | Q2_nodisk  |            50 |      3 |          0 |           250353 |         0.018  |         0.018  |         0.018  |        nan      |
| mongodb    | PROFILE_C_SEVERE   | Q1         |             1 |      3 |         41 |           500000 |       nan      |       nan      |       nan      |          1.1395 |
| mongodb    | PROFILE_C_SEVERE   | Q1         |            10 |      3 |         20 |           500000 |       nan      |       nan      |       nan      |        nan      |
| mongodb    | PROFILE_C_SEVERE   | Q1         |            50 |      3 |          0 |           500000 |       nan      |       nan      |       nan      |        nan      |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk    |             1 |      3 |         13 |           250353 |         0.0274 |         0.0255 |         0.0276 |          2.3789 |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk    |            10 |      3 |         10 |           250353 |         0.0364 |         0.0179 |         0.0364 |        nan      |
| mongodb    | PROFILE_C_SEVERE   | Q2_disk    |            50 |      3 |          0 |           250353 |       nan      |       nan      |       nan      |        nan      |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk  |             1 |      3 |         13 |           250353 |         0.0276 |         0.0252 |         0.0277 |          2.4365 |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk  |            10 |      3 |         10 |           250353 |         0.0359 |         0.0359 |         0.0359 |        nan      |
| mongodb    | PROFILE_C_SEVERE   | Q2_nodisk  |            50 |      3 |          0 |           250353 |       nan      |       nan      |       nan      |        nan      |
| postgresql | PROFILE_A_BASELINE | Q1         |             1 |      3 |         15 |           500000 |         0.0159 |         0.0153 |         0.0163 |          0.1572 |
| postgresql | PROFILE_A_BASELINE | Q1         |            10 |      3 |         10 |           500000 |         0.0571 |         0.0449 |         0.0573 |        nan      |
| postgresql | PROFILE_A_BASELINE | Q1         |            50 |      3 |          0 |           500000 |       nan      |       nan      |       nan      |        nan      |
| postgresql | PROFILE_A_BASELINE | Q2_4MB     |             1 |      3 |        277 |           500000 |         0.0019 |         0.0019 |         0.0019 |          0.0407 |
| postgresql | PROFILE_A_BASELINE | Q2_4MB     |            10 |      3 |        170 |           500000 |         0.0043 |         0.0039 |         0.0043 |        nan      |
| postgresql | PROFILE_A_BASELINE | Q2_4MB     |            50 |      3 |        164 |           500000 |         0.0043 |         0.0043 |         0.0044 |        nan      |
| postgresql | PROFILE_A_BASELINE | Q2_64MB    |             1 |      3 |        281 |           500000 |         0.0018 |         0.0018 |         0.002  |          0.0407 |
| postgresql | PROFILE_A_BASELINE | Q2_64MB    |            10 |      3 |        166 |           500000 |         0.0043 |         0.0042 |         0.0045 |        nan      |
| postgresql | PROFILE_A_BASELINE | Q2_64MB    |            50 |      3 |        166 |           500000 |         0.0043 |         0.0042 |         0.0043 |        nan      |
| postgresql | PROFILE_B_MEDIUM   | Q1         |             1 |      3 |         15 |           500000 |         0.0155 |         0.0154 |         0.0162 |          0.1569 |
| postgresql | PROFILE_B_MEDIUM   | Q1         |            10 |      3 |          0 |           500000 |         0.1685 |         0.1685 |         0.1685 |        nan      |
| postgresql | PROFILE_B_MEDIUM   | Q1         |            50 |      3 |          0 |           500000 |       nan      |       nan      |       nan      |        nan      |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB     |             1 |      3 |        167 |           500000 |         0.0022 |         0.002  |         0.0023 |          0.0407 |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB     |            10 |      3 |         94 |           500000 |         0.0038 |         0.0038 |         0.0039 |        nan      |
| postgresql | PROFILE_B_MEDIUM   | Q2_4MB     |            50 |      3 |        104 |           500000 |         0.0034 |         0.0034 |         0.0035 |        nan      |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB    |             1 |      3 |        160 |           500000 |         0.0022 |         0.002  |         0.0024 |          0.0408 |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB    |            10 |      3 |         93 |           500000 |         0.0039 |         0.0038 |         0.004  |        nan      |
| postgresql | PROFILE_B_MEDIUM   | Q2_64MB    |            50 |      3 |        103 |           500000 |         0.0035 |         0.0035 |         0.0035 |        nan      |
| postgresql | PROFILE_C_SEVERE   | Q1         |             1 |      3 |          9 |           500000 |         0.0194 |         0.0192 |         0.0204 |          0.1548 |
| postgresql | PROFILE_C_SEVERE   | Q1         |            10 |      3 |          0 |           500000 |       nan      |       nan      |       nan      |        nan      |
| postgresql | PROFILE_C_SEVERE   | Q1         |            50 |      3 |          0 |           500000 |       nan      |       nan      |       nan      |        nan      |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB     |             1 |      3 |         62 |           500000 |         0.0029 |         0.0028 |         0.003  |          0.0403 |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB     |            10 |      3 |         47 |           500000 |         0.0038 |         0.0032 |         0.0039 |        nan      |
| postgresql | PROFILE_C_SEVERE   | Q2_4MB     |            50 |      3 |         50 |           500000 |         0.0036 |         0.0036 |         0.0036 |        nan      |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB    |             1 |      3 |         63 |           500000 |         0.0028 |         0.0028 |         0.003  |          0.0402 |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB    |            10 |      3 |         44 |           500000 |         0.0041 |         0.0035 |         0.0044 |        nan      |
| postgresql | PROFILE_C_SEVERE   | Q2_64MB    |            50 |      3 |         50 |           500000 |         0.0036 |         0.0036 |         0.0036 |        nan      |

---

## 7. Recomendaciones técnicas para despliegues documentales en la nube

*(Todas las recomendaciones se acotan estrictamente a este host Windows 11/WSL2, ventanas reducidas `20/90/20 s` y 3 repeticiones.)*

1. **Ajustar `work_mem` en agregaciones JSONB sin `LIMIT` (basado en PG `Q1`, Tabla 2 y `pg_explain_q1.txt`):** En este entorno, dejar `work_mem = 4 MB` en `Q1` provocó volcado temporal en el 100 % de las corridas completadas (`spill_delta = 416–754` archivos) y saturación total en `c=50`. Para cargas analíticas JSONB similares conviene dimensionar `work_mem` por sesión junto con un *pool* de conexiones acotado.
2. **Alinear tipo de índice y consulta en filtros temporales JSONB (basado en `pg_explain_q2_4MB.txt` vs `mongo_explain_q2.json`):** En `Q2`, MongoDB redujo la lectura a `250,353` documentos mediante índice, mientras PostgreSQL ejecutó `Parallel Seq Scan` sobre `500,000` filas porque `idx_orders_timestamp` indexa texto y la consulta castea `::timestamptz`. Crear el índice funcional con el mismo tipo (`timestamptz`) evita el escaneo completo.
3. **Evitar sobreasignar concurrencia (`c=50`) bajo límites estrictos de CPU (`1.0–2.0` vCPU) (basado en Tabla 1 y Figura 2):** En `Severe (1 CPU)` con `c=50`, ambos motores registraron `100 %` de fallo en `Q1` (y MongoDB también en `Q2`) con `1,422–1,585 s` de throttling CFS. Limitar la concurrencia máxima en cola de aplicación mantiene el sistema en zonas operativas (`c=1` o `c=10`).
4. **Aprovechar `LIMIT` junto a `ORDER BY` / `$sort` para *top-K* en RAM (basado en `pg_explain_q2_4MB.txt` y Tabla 2):** En `Q2`, tanto `top-N heapsort` (`275 kB` en PostgreSQL) como el `$sort + $limit` de MongoDB evitaron cualquier volcado a disco (`spill_delta = 0`), logrando en `Baseline c=1` `3.12 QPS` (`PG Q2_64MB`) y `1.88 QPS` (`Mongo Q2_nodisk`).

---

## 8. Limitaciones y desviaciones

> Una versión preliminar de las mediciones no fue generada por el ejecutor final y fue descartada; todos los resultados de este reporte provienen de las corridas registradas en `results/` con `benchmark_runner.py` v2, validadas con `validate_csv.py`.

1. **Ventanas reducidas:** Se utilizaron ventanas de `20s warmup / 90s medición / 20s cooldown` y `QUERY_TIMEOUT_S = 120s` en lugar de `60s / 300s / 60s` del playbook; en celdas lentas (`< 100` muestras), `P99 ≈ máximo`.
2. **Versiones de imágenes:** Se utilizó `postgres:16-alpine` (`16.15`) y `mongo:latest` (`9.0.4`) sin fijar por *digest* SHA-256.
3. **Índices adicionales en PostgreSQL:** `init_postgres.sql` incluye `idx_orders_order_id` y `idx_orders_gin`, y `idx_orders_timestamp` es B-Tree sobre texto frente al cast `::timestamptz` de Q2.
4. **Generador de carga en el mismo host:** Los clientes Python (`c = 1, 10, 50`) corrieron en el mismo host Windows 11 / WSL2 que Docker.
5. **Comparabilidad de memoria RSS y métricas parciales de CPU:** `container_memory_rss` mide memoria distinta en WiredTiger y PostgreSQL; además, en `mongodb` Medium/Severe Q1 `container_cpu_usage_seconds_total` registró `0.0` (excluido de M3).
6. **Alcance de repeticiones (`results/ALCANCE.txt`):** Se completaron **3 pasadas completas (`[1, 2, 3]`)** con **162 filas consolidadas**, ventana real de **90 s** y validación **`VÁLIDO`** sin pasadas parciales excluidas.

---

## Anexo A. Respuestas a las preguntas del revisor (Diapositiva 11)

| Pregunta del revisor | Respuesta respaldada con evidencia del repositorio |
|---|---|
| **1. ¿El baseline es comparable?** | Sí. Mismo dataset `orders.json` (`500,000` docs, `seed=42`), mismas consultas Q1/Q2 (`payment.totals.final_total`) e idénticos límites cgroups v2 (`4 CPU / 4096 MB` verificados en `docker_limits_real`, §1–§2). |
| **2. ¿Las latencias son P50/P95/P99 o solo promedios?** | P50, P95 y P99 exactos sobre consultas completadas en Tabla 1 (`tabla_resultados_por_celda.md`); las celdas sin consultas completadas quedan como `—` y se reportan aparte en Tabla 2. |
| **3. ¿Hubo throttling CFS? ¿Cuántos segundos?** | Sí. Medido como delta por ventana de 90 s (Tabla 1 y Figura 2): desde `0.00 s` en Baseline `c=1` hasta `1,583.90 s` en MongoDB Severe `Q1 c=50` y `1,519.39 s` en PostgreSQL Severe `Q1 c=50`. |
| **4. ¿Spill a disco o OOM? ¿En qué perfil y concurrencia?** | Spill real detectado por `temp_files` en PostgreSQL `Q1` (Baseline `c=1,10`, Medium `c=1,10`, Severe `c=1`, Tabla 2); `0` spills en `Q2`; `oom_kill_delta = 0` en todos los perfiles y saturación `100 %` en `c=50` de Q1 (y Severe Q2 MongoDB). |
| **5. ¿Cuántas repeticiones y cómo se resume?** | 3 repeticiones completas (`pasadas 1, 2, 3`; 162 filas), resumidas por celda mediante **mediana y mín–máx** en Tabla 1 y Figura 1. |
| **6. ¿El plan de ejecución respalda el cuello de botella?** | Sí. `results/logs/pg_explain_q1.txt` muestra `external merge Disk: 247,720 kB` y sobreestimación de `16.5M` filas; `pg_explain_q2_4MB.txt` muestra `top-N heapsort (275 kB)` sin spill; `mongo_explain_q2.json` muestra `IXSCAN` sobre `250,353` docs (§5). |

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
