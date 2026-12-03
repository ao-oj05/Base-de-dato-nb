-- =============================================================================
-- Q2 — PostgreSQL JSONB: Massive Sort & Top-K (estrés de work_mem)
-- =============================================================================
-- Propósito:
--   Equivalente funcional al Q2 de MongoDB. Ordena todos los pedidos
--   completados de 2026 por importe final descendente y retiene los 1000
--   con mayor valor. El parámetro work_mem determina si el sort se ejecuta
--   completamente en RAM o se vuelca al disco (external sort / spill).
--
--   Dos variantes:
--     Variante A — work_mem = 4MB  (provoca spill con datos grandes → más lento)
--     Variante B — work_mem = 64MB (sort en RAM cuando es posible → más rápido)
--
--   Medir la diferencia de tiempo entre A y B cuantifica el costo del spill
--   a disco bajo restricción de memoria, equivalente al allowDiskUse de MongoDB.
--
-- Tabla esperada:
--   CREATE TABLE orders (id UUID PRIMARY KEY, data JSONB NOT NULL);
--
-- Uso:
--   psql -U benchuser -d benchmark -f queries/pg_q2_sort.sql
-- =============================================================================


-- =============================================================================
-- VARIANTE A — work_mem reducido (4 MB)
-- Con datasets medianos/grandes, PostgreSQL vuelca segmentos del sort
-- al disco (external merge sort), incrementando latencia de I/O.
-- =============================================================================

-- Reducir work_mem solo para esta sesión (no afecta otras conexiones).
SET work_mem = '4MB';

-- -----------------------------------------------------------------------------
-- VARIANTE DE DIAGNÓSTICO (comentada): EXPLAIN ANALYZE con buffers
-- Muestra si el sort usa "Sort Method: external merge" (spill) o "quicksort".
-- -----------------------------------------------------------------------------
/*
EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT)
*/

SELECT
  -- Extrae el identificador del pedido desde el campo JSONB raíz.
  data->>'order_id'                                              AS order_id,

  -- Extrae el ID del cliente navegando el objeto anidado.
  data->'customer'->>'id'                                        AS customer_id,

  -- Extrae el importe final y lo castea a numeric para el ordenamiento correcto.
  -- Sin el cast, el ORDER BY ordenaría lexicográficamente (texto), no numéricamente.
  (data->'payment'->'totals'->>'final_total')::numeric           AS final_total

FROM orders

WHERE
  -- Filtra pedidos con estado de pago "completed".
  data->'payment'->>'status' = 'completed'

  -- Filtra pedidos con timestamp >= 2026-01-01.
  -- El cast a timestamptz permite comparación temporal correcta.
  AND (data->>'timestamp')::timestamptz >= '2026-01-01 00:00:00Z'

ORDER BY
  -- Ordena por importe final de forma descendente.
  -- Con work_mem = 4MB, grandes datasets provocarán external merge sort (spill).
  (data->'payment'->'totals'->>'final_total')::numeric DESC

-- Retiene solo los 1000 pedidos de mayor valor.
LIMIT 1000;


-- =============================================================================
-- VARIANTE B — work_mem amplio (64 MB)
-- El sort ocurre completamente en memoria siempre que el set filtrado
-- quepa en 64 MB. Evita el I/O de disco y reduce significativamente
-- la latencia en comparación con la Variante A.
-- =============================================================================

-- Ampliar work_mem solo para esta sesión.
SET work_mem = '64MB';

-- -----------------------------------------------------------------------------
-- VARIANTE DE DIAGNÓSTICO (comentada): EXPLAIN ANALYZE con buffers
-- Con work_mem suficiente, el Sort Method debería mostrar "quicksort" o
-- "top-N heapsort" en lugar de "external merge".
-- -----------------------------------------------------------------------------
/*
EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT)
*/

SELECT
  data->>'order_id'                                              AS order_id,
  data->'customer'->>'id'                                        AS customer_id,
  (data->'payment'->'totals'->>'final_total')::numeric           AS final_total

FROM orders

WHERE
  data->'payment'->>'status' = 'completed'
  AND (data->>'timestamp')::timestamptz >= '2026-01-01 00:00:00Z'

ORDER BY
  -- Con work_mem = 64MB, este sort debería ejecutarse completamente en RAM.
  (data->'payment'->'totals'->>'final_total')::numeric DESC

LIMIT 1000;

-- Restaurar work_mem al valor por defecto de la sesión (buena práctica).
RESET work_mem;
