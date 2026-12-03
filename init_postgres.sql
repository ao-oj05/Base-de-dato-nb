-- =============================================================================
-- Inicialización de PostgreSQL para el benchmark JSONB
-- IT2iD Bases de Datos en la Nube
-- =============================================================================

-- Tabla principal: documentos JSON almacenados como JSONB
CREATE TABLE IF NOT EXISTS orders (
    id UUID PRIMARY KEY,
    data JSONB NOT NULL
);

-- Índice B-Tree sobre timestamp extraído del JSONB
CREATE INDEX IF NOT EXISTS idx_orders_timestamp
    ON orders ((data->>'timestamp'));

-- Índice B-Tree sobre order_id extraído del JSONB
CREATE INDEX IF NOT EXISTS idx_orders_order_id
    ON orders ((data->>'order_id'));

-- Índice GIN para búsquedas generales dentro del JSONB (opcional pero útil)
CREATE INDEX IF NOT EXISTS idx_orders_gin
    ON orders USING GIN (data);

-- Configuración de rendimiento para el benchmark
ALTER SYSTEM SET shared_buffers = '256MB';
ALTER SYSTEM SET work_mem = '64MB';
ALTER SYSTEM SET max_parallel_workers_per_gather = 2;
ALTER SYSTEM SET enable_hashagg = ON;
ALTER SYSTEM SET enable_sort = ON;

SELECT pg_reload_conf();

-- Confirmar creación
SELECT 'PostgreSQL inicializado para benchmark JSONB' AS status;

