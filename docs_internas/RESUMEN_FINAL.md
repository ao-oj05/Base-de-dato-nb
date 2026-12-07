# Resumen Final de Entrega — IT2iD Bases de Datos en la Nube

**Fecha:** 2026-12-06  
**Repositorio:** `ao-oj05/Base-de-dato-nb` (rama `main`)  
**Commit de reporte/PDF/datos:** `cf1b2a8` *(seguido por el commit de `docker_inspect_severe_sin_swap_c50.txt` UTF-8 y el commit de este `RESUMEN_FINAL.md`)*

---

## 1. Resultados de `validate_csv.py` (los 3 CSV)

1. **Matriz principal (`results/measurements_consolidated.csv`, ventana `90 s`):**
   ```text
   python validate_csv.py results/measurements_consolidated.csv --measure 90
   Filas: 162 | celdas: 54 | repeticiones por celda (min/max): 3/3
   {'ok': 119, 'error': 30, 'spill': 13}
   RESULTADO: VÁLIDO
   ```
2. **Corrida suplementaria 1 sin swap (`results/suplementaria_sin_swap.csv`, `Q1 c=1, 10`, ventana `300 s`):**
   ```text
   python validate_csv.py results/suplementaria_sin_swap.csv --measure 300
   Filas: 12 | celdas: 4 | repeticiones por celda (min/max): 3/3
   {'ok': 6, 'spill': 3, 'timeout': 3}
   RESULTADO: VÁLIDO
   ```
3. **Corrida suplementaria 2 sin swap (`results/suplementaria_sin_swap_c50.csv`, `Q1 c=50`, ventana `300 s`):**
   ```text
   python validate_csv.py results/suplementaria_sin_swap_c50.csv --measure 300
   Filas: 6 | celdas: 2 | repeticiones por celda (min/max): 3/3
   {'oom': 3, 'timeout': 3}
   RESULTADO: VÁLIDO
   ```

---

## 2. Qué quedó hecho

- **Fase 1 (evidencia y limpieza):**
  - `results/logs/docker_inspect_limits.txt` (límites reales Baseline).
  - `analysis/make_spill_oom_log.py` y `results/logs/spill_oom_evidence.log`.
  - `results/piloto.csv` (`VÁLIDO`, `--measure 30`) y `results/piloto_details.jsonl`.
  - Comentarios corregidos en `queries/mongo_q1_unwind.js` y `queries/pg_q1_jsonb.sql` (`3 ítems / ~1.5M`).
  - Documentos internos movidos a `docs_internas/`.
- **Fase 2 — Corrida suplementaria 1 (`PROFILE_C_SEVERE` sin swap, `Q1 c=1, 10`, `60/300/60 s`):**
  - `docker-compose.yml` actualizado con `memswap_limit: 1024m` en `mongo_severe` y `postgres_severe`.
  - `results/logs/docker_inspect_severe_sin_swap.txt` (`Memory = MemorySwap = 1073741824` bytes).
  - `results/suplementaria_sin_swap.csv` y `_details.jsonl`: 12 filas (`ok: 6, spill: 3, timeout: 3`, `oom_kill_delta = 0`).
- **Fase 2 — Corrida suplementaria 2 (`PROFILE_C_SEVERE` sin swap, `Q1 c=50`, `60/300/60 s`):**
  - `results/logs/docker_inspect_severe_sin_swap_c50.txt` (UTF-8 con encabezado y `Memory = MemorySwap = 1073741824` bytes).
  - `results/suplementaria_sin_swap_c50.csv` y `_details.jsonl`: 6 filas (`postgresql Q1 c=50`: **`status=oom` 3/3**, `oom_kill_delta = 16, 22, 17`, `max_rss_mb = 962.66–962.85 MB`; `mongodb Q1 c=50`: **`status=timeout` 3/3**, `oom_kill_delta = 0`, `max_rss_mb = 669.31–724.13 MB`).
- **Reporte, PDF y documentación:**
  - `reporte/243687_AliciaJacqueline_ReportePractica.md` actualizado: contradicción sobre el swap corregida a hipótesis no demostrada (§2, §6, §7, §8, Anexo A), P99 fiable en §9.2 y nota de ventanas `300 s` vs `90 s`, nueva **§9.4 Corrida suplementaria 2: `c=50` sin swap**, y actualización de §9.3 y Anexo A.
  - Auditoría numérica (`analysis/output/auditoria_cifras.txt`): `pendientes: 0`.
  - PDF regenerado (`2212.0 KB`) en `reporte/`, raíz de `benchmark/` y raíz del workspace.
  - `README.md` y `ENTREGA_CHECKLIST.md` actualizados.

---

## 3. Qué no se pudo hacer y por qué

1. **Grupo (b) original de la corrida suplementaria (`mongodb Q2_nodisk` y `postgresql Q2_4MB`, `severe` sin swap, `c=10`):**
   - **No ejecutada: tiempo.** El equipo estuvo suspendido de `15:09` a `17:59`, superando el corte duro de las `17:45`. Además, `Q2` con `LIMIT 1000` usa *top-N* en memoria (`275 kB` en PostgreSQL) y no estresa memoria, por lo que se priorizó `c=50` de `Q1` en la corrida suplementaria 2 (§9.2 y §9.4).
2. **`docker inspect` de los perfiles `medium` y `severe` con swap por defecto (matriz principal):**
   - No capturado para no interrumpir las corridas suplementarias; documentado en §1.2 como `no verificado con docker inspect`.
3. **Verificación de matrícula (`243687` vs `2436874`):**
   - Se mantuvo `243687` en el reporte y nombres de archivo. Confirmar antes de entregar en plataforma si corresponde `243687` o `2436874`.

---

## 4. Cifras o afirmaciones sin respaldo de archivo

- **Ninguna** (`analysis/output/auditoria_cifras.txt`: `pendientes: 0`).
