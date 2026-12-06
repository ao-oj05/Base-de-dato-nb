# Resumen Ejecutivo para Alicia — Entrega IT2iD

## Qué quedó listo
- **3 pasadas completas (162 filas, 54/54 celdas, 3/3 repeticiones)** ejecutadas con `benchmark_runner.py` v2 y validadas como **`VÁLIDO`** (`validate_csv.py --measure 90`).
- **Planes reales** en `results/logs/` (`mongo_explain_q1.json`, `mongo_explain_q2.json`, `pg_explain_q1.txt`, `pg_explain_q2_4MB.txt`, `pg_explain_q2_64MB.txt`).
- **Tablas, M3 y 5 figuras PNG** en `analysis/output/`, con auditoría numérica (`analysis/output/auditoria_cifras.txt`: **0 pendientes**) y prueba de reproducibilidad superada en clon temporal.
- **Reporte final:** `reporte/243687_AliciaJacqueline_ReportePractica.md` y `.pdf` (copiado también en la raíz para subir a Classroom).
- **Rama `entrega-final`** con los 13 commits en orden y etiqueta local `v1.0-entrega`.

## Qué debes saber (limitaciones / riesgos honestos)
- Ventanas reducidas (`20/90/20 s`, `timeout=120s`) en lugar de `60/300/60 s`.
- Celdas `< 100` consultas completadas tienen `P99 ≈ máximo` (marcado en Tabla 1).
- En `mongodb` Medium/Severe `Q1`, `cpu_usage_seconds` devolvió `0.0` (excluido de M3).
- El RSS entre MongoDB (WiredTiger) y PostgreSQL (`shared_buffers`/page cache) no es directamente comparable.

## 8 cifras clave para defender oralmente (con su archivo de origen)
1. **MongoDB Baseline Q1 (`c=1` → `c=10` → `c=50`):** P99 mediana `1,883.23 ms` → `13,267.34 ms` → `75,279.56 ms` (`tabla_resultados_por_celda.md`).
2. **MongoDB Q1 `c=1` bajo contención (Baseline → Medium → Severe):** P99 sube `1,883.23` → `2,060.36` (+9.4 %) → `3,046.29 ms` (+61.8 %) (`tabla_resultados_por_celda.md`).
3. **PostgreSQL Q1 `c=1` (Baseline → Severe):** P99 pasa de `7,786.44 ms` a `11,395.58 ms` (+46.4 %, con `<100` muestras) (`tabla_resultados_por_celda.md`).
4. **Saturación en `c=50` Q1:** `100 %` de fallo (`0` completadas en 90 s) en PostgreSQL en los 3 perfiles y en MongoDB en Medium/Severe (`tabla_fallos_spill_oom.md`).
5. **Spill real en PostgreSQL Q1:** `spill_delta = 754` archivos temporales en Baseline `c=1` y `External Merge Disk: 247,720 kB` (`tabla_fallos_spill_oom.md`, `results/logs/pg_explain_q1.txt`).
6. **Sobreestimación del planificador PG Q1:** estima `16,503,927` filas vs `1,373,334` reales para `100` grupos (`pg_explain_q1.txt`).
7. **Por qué PG Q2 (`4MB` vs `64MB`) no derramó:** `top-N heapsort` usa solo `275 kB` (< `4 MB`), con `spill_delta = 0` (`pg_explain_q2_4MB.txt`, `tabla_fallos_spill_oom.md`).
8. **MongoDB Q2 vs PG Q2 (`IXSCAN` vs `Seq Scan`):** MongoDB examina `250,353` docs (`569 ms` en reposo) usando índice en `timestamp`, mientras PG escanea `500,000` filas por el cast `::timestamptz` (`mongo_explain_q2.json`, `pg_explain_q2_4MB.txt`).

## Comandos exactos para hacer el push
```powershell
cd "c:\Users\Jacqueline\OneDrive\Desktop\Api Bd zen la Nube\benchmark"
git push -u origin entrega-final
git push origin v1.0-entrega
```
