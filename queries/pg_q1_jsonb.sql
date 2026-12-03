-- =============================================================================
-- Q1 — PostgreSQL JSONB: Unwind (jsonb_array_elements), Filter & Grouping
-- =============================================================================
-- Propósito:
--   Equivalente funcional al Q1 de MongoDB. Desanida el array JSONB `items`
--   de cada pedido, filtra items con precio > 50 y agrupa por país y categoría
--   calculando ingresos totales, promedio y conteo de líneas.
--
-- Tabla esperada:
--   CREATE TABLE orders (
--     id   UUID PRIMARY KEY,
--     data JSONB NOT NULL
--   );
--
-- Índices recomendados (ver db_loader.py -> ensure_indexes):
--   CREATE INDEX ON orders USING GIN (data);
--   CREATE INDEX ON orders ((data->>'timestamp'));
--
-- Uso:
--   psql -U benchuser -d benchmark -f queries/pg_q1_jsonb.sql
-- =============================================================================


-- -----------------------------------------------------------------------------
-- VARIANTE DE DIAGNÓSTICO (comentada): EXPLAIN ANALYZE con buffers
-- Descomentar para capturar el plan de ejecución real y estadísticas de I/O.
-- Muestra si PostgreSQL usa Seq Scan, Index Scan o Bitmap Scan, y cuántos
-- bloques se leen de caché vs disco (shared_hit, shared_read).
-- -----------------------------------------------------------------------------
/*
EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT)
*/

SELECT
  -- -------------------------------------------------------------------------
  -- Extrae el país del cliente navegando el objeto JSONB anidado.
  -- El operador ->> devuelve texto; -> devuelve JSONB (para sub-objetos).
  -- -------------------------------------------------------------------------
  data->'customer'->'geo'->>'country'                          AS country,

  -- -------------------------------------------------------------------------
  -- Extrae la categoría del ítem desde el alias `item` generado por
  -- jsonb_array_elements (ver cláusula FROM abajo).
  -- -------------------------------------------------------------------------
  item->>'category'                                             AS category,

  -- -------------------------------------------------------------------------
  -- Calcula el ingreso total por grupo: suma de (qty × price).
  -- Se castea a numeric porque los valores JSONB son texto por defecto.
  -- -------------------------------------------------------------------------
  SUM(
    (item->>'qty')::numeric * (item->>'price')::numeric
  )                                                             AS total_revenue,

  -- -------------------------------------------------------------------------
  -- Promedio de (qty × price) por grupo.
  -- -------------------------------------------------------------------------
  AVG(
    (item->>'qty')::numeric * (item->>'price')::numeric
  )                                                             AS avg_revenue,

  -- -------------------------------------------------------------------------
  -- Número de líneas de pedido que satisfacen el filtro en este grupo.
  -- -------------------------------------------------------------------------
  COUNT(*)                                                      AS count

FROM
  orders,

  -- -------------------------------------------------------------------------
  -- jsonb_array_elements desanida el array data->'items'.
  -- Equivalente al $unwind de MongoDB: genera una fila por cada elemento
  -- del array. Con 500K pedidos y ~5 items promedio → ~2.5M filas intermedias.
  -- -------------------------------------------------------------------------
  jsonb_array_elements(data->'items') AS item

WHERE
  -- -------------------------------------------------------------------------
  -- Filtra items con precio unitario mayor a 50.
  -- El cast ::numeric es necesario porque JSONB almacena los números
  -- como cadenas de texto cuando se extrae con ->>.
  -- Sin un índice funcional sobre este campo, PostgreSQL ejecuta
  -- un Full Seq Scan + función por cada fila → carga alta de CPU.
  -- -------------------------------------------------------------------------
  (item->>'price')::numeric > 50

GROUP BY
  -- Agrupa por las dos primeras columnas del SELECT (notación posicional).
  1, 2

ORDER BY
  -- Ordena descendentemente por ingreso total para ver los grupos más rentables.
  total_revenue DESC;
