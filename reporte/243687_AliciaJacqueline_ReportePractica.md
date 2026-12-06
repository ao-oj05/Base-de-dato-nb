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
| **MongoDB** | `mongo:latest` (`9.0.4`, WiredTiger, sin sharding) | `wt_cache_max_bytes = 1,610,612,736` (1,536 MB en Baseline) | Colección `orders`; índices simples en `timestamp` y `order_id` |
| **PostgreSQL** | `postgres:16-alpine` (`16.15`) | `shared_buffers = 16384` (128 MB), `work_mem = 4096` (4 MB en Q1; `4MB`/`64MB` por sesión en Q2), `max_parallel_workers_per_gather = 2`, `max_connections = 100` | Tabla `orders(id UUID PK, data JSONB NOT NULL)`; índices `idx_orders_timestamp`, `idx_orders_order_id` y `idx_orders_gin` (GIN) |

---

## 2. Método de medición y verificación del baseline

- **Dataset y verificación previa:** Ambos motores fueron cargados con el mismo archivo `orders.json` (**500,000 documentos JSON** generados con `synthetic_data_generator.py --seed 42`, 3 niveles de anidamiento, promedio 3 ítems). Antes de cada corrida, `benchmark_runner.py` verificó `docs == 500000` y los límites reales del contenedor con `docker inspect`.
- **Celda piloto (Diapositiva 13):** Antes de la matriz completa se validó la celda piloto (`postgresql`, `PROFILE_A_BASELINE`, `Q1`, `c=1`, `run=1`, ventana reducida `10s / 30s / 10s`), obteniendo `n_ok=4`, `throughput_qps=0.133`, `latency_p50_ms=7036.04 ms`, `latency_p95_ms=9258.47 ms`, `latency_p99_ms=9506.63 ms`, `cpu_throttled_seconds=0.0 s`, `max_rss_mb=77.53 MB`, `spill_delta=78`, `cpu_usage_seconds=36.222 s`, `status=spill`, validada como **`VÁLIDO`** por `validate_csv.py --measure 30`.
- **Ventanas de ejecución y timeout por consulta:** Frente al protocolo ideal del playbook (`60s warmup / 300s medición / 60s cooldown`), las pasadas completas se ejecutaron con ventanas acotadas (`20s warmup / 90s medición / 20s cooldown`) y `QUERY_TIMEOUT_S = 120s` por consulta individual para completar pasadas balanceadas dentro del tiempo disponible. Las consultas que excedieron 120 s se registraron como timeout y **no** entraron al cálculo de latencias ni de `throughput_qps`.
- **Flush de caché (`cache_flush_ok`):** Previo a cada corrida se ejecutó `sync; echo 3 > /proc/sys/vm/drop_caches` dentro del contenedor (`docker exec`); el campo `cache_flush_ok` en `*_details.jsonl` registró `true` cuando el comando tuvo éxito en el kernel Linux compartido de WSL2.
- **`mem_swappiness` en cgroups v2:** La directiva `mem_swappiness` de cgroups v1 no existe en Docker bajo cgroups v2, por lo que no se declara en `docker-compose.yml`; el control de memoria se aplicó mediante el límite duro `Memory` de cgroups v2.
- **Esquema real de Q2 (`payment.totals.final_total`):** El playbook abrevia el campo como `payment.final_total`, mientras que la ruta real en `orders.json`, `queries/` y `benchmark_runner.py` es `payment.totals.final_total` (idéntica en ambos motores).
- **Resumen estadístico:** Cada celda (`motor × perfil × query_id × concurrencia`) se resume con **mediana** y rango **mín–máx** de las repeticiones completadas. Los fallos (`oom`, `timeout`, `error`) se excluyen de latencias y se reportan aparte como tasa de fallo.

---

## 3. Resultados consolidados

*(Pendiente de completar en Fase 2 con los datos consolidados tras `results/ALL_DONE`.)*

---

## 4. Análisis gráfico

*(Pendiente de completar en Fase 2 con las 5 figuras generadas tras `results/ALL_DONE`.)*

---

## 5. Planes de ejecución

*(Pendiente de completar en Fase 2 con los planes reales de `results/logs/`.)*

---

## 6. Interpretación y respuesta a M1, M2 y M3

*(Pendiente de completar en Fase 2 con los resultados y métricas M3 consolidadas.)*

---

## 7. Recomendaciones técnicas para despliegues documentales en la nube

*(Pendiente de completar en Fase 2 con base en celdas y figuras verificadas.)*

---

## 8. Limitaciones y desviaciones

> Una versión preliminar de las mediciones no fue generada por el ejecutor final y fue descartada; todos los resultados de este reporte provienen de las corridas registradas en `results/` con `benchmark_runner.py` v2, validadas con `validate_csv.py`.

1. **Ventanas reducidas:** Se utilizaron ventanas de `20s warmup / 90s medición / 20s cooldown` y `QUERY_TIMEOUT_S = 120s` en lugar de `60s / 300s / 60s` del playbook para hacer viable la ejecución completa antes de la entrega.
2. **Versiones de imágenes:** Se utilizó `postgres:16-alpine` (`16.15`) y `mongo:latest` (`9.0.4`) en lugar de etiquetas fijas por *digest* SHA-256.
3. **Índices adicionales en PostgreSQL:** `init_postgres.sql` incluye `idx_orders_order_id` y `idx_orders_gin` además de `idx_orders_timestamp`. Asimismo, `idx_orders_timestamp` es un B-Tree sobre texto `(data->>'timestamp')`, mientras que Q2 castea `(data->>'timestamp')::timestamptz`.
4. **Generador de carga en el mismo host:** Los clientes Python concurrentes (`c = 1, 10, 50`) corrieron en el mismo host Windows 11 / WSL2 (20 hilos lógicos, 15.71 GB RAM) que los contenedores Docker.
5. **Comparabilidad de memoria RSS:** `container_memory_rss` en MongoDB refleja principalmente memoria anónima de la caché WiredTiger, mientras que en PostgreSQL excluye gran parte de la *page cache* del sistema operativo y no es directamente comparable entre motores.
6. **Alcance de repeticiones:** *(Se precisará en Fase 2 a partir de `results/ALCANCE.txt`.)*
