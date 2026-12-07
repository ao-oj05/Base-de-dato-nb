# Resumen Final de Entrega — IT2iD Bases de Datos en la Nube

**Fecha:** 2026-12-06  
**Repositorio:** `ao-oj05/Base-de-dato-nb` (rama `main`)  
**Commit etiquetado como `v1.0-entrega`:** `ed76547`  
*(Seguido por el commit de actualización de este `RESUMEN_FINAL.md`, sin mover la etiqueta `v1.0-entrega`.)*

---

## 1. Resultados de `validate_csv.py` (todos los CSV generados)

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
4. **Corrida suplementaria 3 con swap (`results/suplementaria_con_swap_c50.csv`):**
   - **No ejecutada:** el arranque de `PROFILE_C_SEVERE` con `docker-compose.swap.yml` (`memswap_limit: 2048m`) quedó bloqueado (`20:29–20:39`) sin levantar los contenedores, dejando menos de 9 minutos antes del corte duro de las `20:48`. Documentado en §9.5 y Anexo C.

---

## 2. Qué quedó hecho

- **Fase 1:** `docker_inspect_limits.txt`, `make_spill_oom_log.py`, `spill_oom_evidence.log`, `piloto.csv` (`VÁLIDO`) + `piloto_details.jsonl`, limpieza de comentarios en `queries/` y movimiento de docs internas a `docs_internas/`.
- **Fase 2 — Suplementaria 1 (`PROFILE_C_SEVERE` sin swap, `Q1 c=1, 10`, `60/300/60 s`):** `memswap_limit: 1024m`, `docker_inspect_severe_sin_swap.txt`, `suplementaria_sin_swap.csv` (12 filas, `VÁLIDO`).
- **Fase 2 — Suplementaria 2 (`PROFILE_C_SEVERE` sin swap, `Q1 c=50`, `60/300/60 s`):** `docker_inspect_severe_sin_swap_c50.txt` (UTF-8), `suplementaria_sin_swap_c50.csv` (6 filas, `VÁLIDO`: PostgreSQL `status=oom` 3/3 con `oom_kill_delta = 16, 22, 17` en `cgroup memory.events`, `restarts=0`, `588–763` conexiones cerradas; MongoDB `status=timeout` 3/3).
- **Fase A & C — Reporte final, PDF, auditoría, changelog y etiqueta:**
  - `reporte/243687_AliciaJacqueline_ReportePractica.md` y `.pdf` (`2388.3 KB`, en `reporte/`, `benchmark/` y raíz del workspace): incluye **Resumen ejecutivo**, §1–§9 (con §9.4 y §9.5), **Anexo A**, **Anexo B**, **Anexo C** (cumplimiento contra el playbook) y **Anexo D** (historial de revisiones).
  - Correcciones de consistencia: sin contradicciones sobre el swap (`grep "absorbi|tampoco|OOMKilled real"` = 0 coincidencias); `spill_delta` de PG `c=50` sin swap marcado como no medible tras OOM; punto 9 de §8 sobre el ejecutor previo a `eb4c9d6`.
  - `CHANGELOG.md` creado en la raíz del repo y enlazado desde `README.md`.
  - `analysis/output/auditoria_cifras.txt`: **`pendientes: 0`**.
  - Etiqueta **`v1.0-entrega`** creada y subida sobre `ed76547`.

---

## 3. Qué no se pudo hacer y por qué

1. **Grupo (b) original (`mongodb Q2_nodisk` y `postgresql Q2_4MB`, `severe` sin swap, `c=10`):** **no ejecutada: tiempo** (suspensión del equipo de `15:09` a `17:59`, corte duro `17:45`; `Q2` con `LIMIT 1000` usa *top-N* de `275 kB` y no estresa memoria).
2. **Corrida suplementaria 3 con swap (`postgresql Q1 c=50`, `docker-compose.swap.yml`):** **no ejecutada: bloqueo de arranque Docker / tiempo** (`20:29–20:39`, insuficiente antes del corte duro de `20:48`).
3. **`docker inspect` de `medium` y `severe` con swap por defecto (matriz principal):** no capturado para no interrumpir corridas en curso; marcado como `no verificado con docker inspect` en §1.2.
4. **Matrícula (`243687` vs `2436874`):** se conservó `243687` en el reporte y nombres de archivo. Verificar antes de entregar en plataforma.

---

## 4. Cifras o afirmaciones sin respaldo de archivo

- **Ninguna** (`analysis/output/auditoria_cifras.txt`: `pendientes: 0`).
