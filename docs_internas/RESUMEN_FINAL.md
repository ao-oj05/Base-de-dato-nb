# Resumen Final de Entrega — IT2iD Bases de Datos en la Nube

**Fecha:** 2026-12-06  
**Repositorio:** `ao-oj05/Base-de-dato-nb` (rama `main`)  
**Commit de contenido/reporte/PDF:** `59e8d45` *(seguido por el commit de este `RESUMEN_FINAL.md`)*

---

## 1. Resultados de `validate_csv.py` (ambos CSV)

1. **Matriz principal (`results/measurements_consolidated.csv`, ventana `90 s`):**
   ```text
   python validate_csv.py results/measurements_consolidated.csv --measure 90
   Filas: 162 | celdas: 54 | repeticiones por celda (min/max): 3/3
   {'ok': 119, 'error': 30, 'spill': 13}
   RESULTADO: VÁLIDO
   ```
2. **Corrida suplementaria sin swap (`results/suplementaria_sin_swap.csv`, ventana `300 s`):**
   ```text
   python validate_csv.py results/suplementaria_sin_swap.csv --measure 300
   Filas: 12 | celdas: 4 | repeticiones por celda (min/max): 3/3
   {'ok': 6, 'spill': 3, 'timeout': 3}
   RESULTADO: VÁLIDO
   ```

---

## 2. Qué quedó hecho

- **Fase 1 (evidencia y limpieza):**
  - `results/logs/docker_inspect_limits.txt` (límites reales Baseline).
  - `analysis/make_spill_oom_log.py` y `results/logs/spill_oom_evidence.log` (evidencia real de `spill_delta`, `oom_kill_delta`, `n_memlimit` y conteo por `status`).
  - `results/piloto.csv` (`VÁLIDO`, `--measure 30`) y `results/piloto_details.jsonl`.
  - Comentarios corregidos en `queries/mongo_q1_unwind.js` y `queries/pg_q1_jsonb.sql` (`3 ítems / ~1.5M`).
  - Documentos internos movidos a `docs_internas/`.
- **Fase 2 (corrida suplementaria `PROFILE_C_SEVERE` sin swap, protocolo `60/300/60 s`, `QUERY_TIMEOUT_S = 120 s`):**
  - `docker-compose.yml` actualizado con `memswap_limit: 1024m` en `mongo_severe` y `postgres_severe` (perfiles A/B sin cambios).
  - `results/logs/docker_inspect_severe_sin_swap.txt` (`Memory = MemorySwap = 1073741824` bytes en ambos contenedores).
  - Grupo (a) completo y validado (`results/suplementaria_sin_swap.csv` y `results/suplementaria_sin_swap_details.jsonl`: `mongodb` y `postgresql`, `Q1`, `c=1` y `c=10`, 3 repeticiones, 12 filas; `oom_kill_delta = 0` en todas las corridas; telemetría CFS válida en las 12 corridas).
- **Reporte, PDF y documentación:**
  - `reporte/243687_AliciaJacqueline_ReportePractica.md` actualizado con correcciones de §1.2, §8 (numeración 1–8 y nota de reintentos según `results/*_details.jsonl` y `results/noche.log`), nueva sección **9. Corrida suplementaria sin swap**, y Anexo A actualizado.
  - Auditoría numérica (`analysis/output/auditoria_cifras.txt`): `pendientes: 0`.
  - PDF regenerado (`2145.9 KB`) en `reporte/243687_AliciaJacqueline_ReportePractica.pdf`, `243687_AliciaJacqueline_ReportePractica.pdf` (raíz de `benchmark/`) y copia en la raíz del workspace.
  - `README.md` y `ENTREGA_CHECKLIST.md` actualizados con el estado real.

---

## 3. Qué no se pudo hacer y por qué

1. **Grupo (b) de la corrida suplementaria (`mongodb Q2_nodisk` y `postgresql Q2_4MB`, `severe` sin swap, `c=10`):**
   - **No ejecutada: tiempo.** Aunque el grupo (a) terminó a las `15:09`, el equipo entró en suspensión/inactividad hasta las `17:59`, superando el corte duro de las `17:45` antes de poder lanzar el grupo (b) (~1.5 h). Quedó documentado explícitamente en §9.2 y `ENTREGA_CHECKLIST.md`.
2. **`docker inspect` de los perfiles `medium` y `severe` con swap por defecto (matriz principal):**
   - No se capturó para no interrumpir la corrida suplementaria `severe` sin swap en curso. En §1.2 del reporte se cambió `"Por defecto Docker = 2× RAM"` por `"no verificado con docker inspect"`.
3. **Verificación de matrícula (`243687` vs `2436874`):**
   - Se mantuvo `243687` en el reporte y en los nombres de archivo del PDF/Markdown. Verificar antes de entregar en plataforma si tu matrícula oficial es `243687` o `2436874`.

---

## 4. Cifras o afirmaciones sin respaldo de archivo

- **Ninguna.** Todas las cifras en prosa y tablas del reporte tienen respaldo directo en `results/measurements_consolidated.csv`, `results/suplementaria_sin_swap.csv`, `results/*_details.jsonl`, `results/piloto.csv`, `results/ALCANCE.txt`, `results/noche.log`, `results/logs/*` y `analysis/output/*` (`auditoria_cifras.txt`: `pendientes: 0`).
