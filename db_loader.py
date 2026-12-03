#!/usr/bin/env python3
"""
db_loader.py — Cargador de datos sintéticos para el benchmark MongoDB vs PostgreSQL JSONB
==========================================================================================
Lee el archivo `orders.json` (JSON Lines, un documento por línea) generado por
`synthetic_data_generator.py` e inserta los documentos en MongoDB y PostgreSQL
en lotes de 5000 documentos, mostrando progreso con tqdm.

Configuración (variables de entorno o valores por defecto):
  MONGO_URI  → mongodb://localhost:27017/benchmark
  PG_HOST    → localhost
  PG_PORT    → 5432
  PG_DB      → benchmark
  PG_USER    → benchuser
  PG_PASS    → benchpass

Uso:
  python db_loader.py [--file orders.json] [--batch-size 5000] [--skip-mongo] [--skip-pg]
"""

import argparse
import json
import os
import sys
import time
import uuid
import logging
from pathlib import Path

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')

import psycopg2
import psycopg2.extras
from pymongo import MongoClient, ASCENDING
from pymongo.errors import BulkWriteError, ConnectionFailure, ServerSelectionTimeoutError
from tqdm import tqdm

# ---------------------------------------------------------------------------
# Configuración de logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constantes y valores por defecto desde variables de entorno
# ---------------------------------------------------------------------------
MONGO_URI  = os.getenv("MONGO_URI",  "mongodb://localhost:27017/benchmark")
PG_HOST    = os.getenv("PG_HOST",    "localhost")
PG_PORT    = int(os.getenv("PG_PORT",    "5435"))
PG_DB      = os.getenv("PG_DB",      "benchmark")
PG_USER    = os.getenv("PG_USER",    "benchuser")
PG_PASS    = os.getenv("PG_PASS",    "benchpass")

DEFAULT_FILE       = "orders.json"
DEFAULT_BATCH_SIZE = 5000
MAX_RETRIES        = 3
RETRY_DELAY_SEC    = 5


# ===========================================================================
# UTILIDADES DE CONEXIÓN (con reintentos)
# ===========================================================================

def conectar_mongo(uri: str, intentos: int = MAX_RETRIES) -> MongoClient:
    """
    Conecta a MongoDB con reintentos. Lanza RuntimeError si falla tras `intentos`.
    """
    for intento in range(1, intentos + 1):
        try:
            log.info(f"Conectando a MongoDB (intento {intento}/{intentos})...")
            cliente = MongoClient(uri, serverSelectionTimeoutMS=10_000)
            # Fuerza una conexión real para validar credenciales/red
            cliente.admin.command("ping")
            log.info("✅ MongoDB conectado.")
            return cliente
        except (ConnectionFailure, ServerSelectionTimeoutError) as e:
            log.warning(f"MongoDB no disponible: {e}")
            if intento < intentos:
                log.info(f"Reintentando en {RETRY_DELAY_SEC}s...")
                time.sleep(RETRY_DELAY_SEC)
    raise RuntimeError(f"No se pudo conectar a MongoDB tras {intentos} intentos.")


def conectar_postgres(intentos: int = MAX_RETRIES) -> psycopg2.extensions.connection:
    """
    Conecta a PostgreSQL con reintentos. Lanza RuntimeError si falla tras `intentos`.
    """
    dsn = {
        "host":     PG_HOST,
        "port":     PG_PORT,
        "dbname":   PG_DB,
        "user":     PG_USER,
        "password": PG_PASS,
        "connect_timeout": 10,
    }
    for intento in range(1, intentos + 1):
        try:
            log.info(f"Conectando a PostgreSQL (intento {intento}/{intentos})...")
            conn = psycopg2.connect(**dsn)
            conn.autocommit = False
            log.info("✅ PostgreSQL conectado.")
            return conn
        except Exception as e:
            log.warning(f"PostgreSQL no disponible todavía ({type(e).__name__}): {e}")
            if intento < intentos:
                log.info(f"Reintentando en {RETRY_DELAY_SEC}s...")
                time.sleep(RETRY_DELAY_SEC)
    raise RuntimeError(f"No se pudo conectar a PostgreSQL tras {intentos} intentos.")


# ===========================================================================
# CARGA EN MONGODB
# ===========================================================================

def cargar_mongo(
    coleccion,
    documentos: list[dict],
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> float:
    """
    Inserta `documentos` en la colección MongoDB en lotes de `batch_size`.
    Devuelve el tiempo total de inserción en segundos.
    """
    total = len(documentos)
    log.info("Limpiando colección orders en MongoDB...")
    coleccion.drop()
    log.info(f"Insertando {total:,} documentos en MongoDB (lotes de {batch_size:,})...")
    
    errores = 0
    inicio = time.perf_counter()

    with tqdm(total=total, unit="doc", desc="MongoDB", colour="green") as barra:
        for i in range(0, total, batch_size):
            lote = documentos[i : i + batch_size]
            try:
                coleccion.insert_many(lote, ordered=False)
            except BulkWriteError as bwe:
                # Continúa aunque algunos documentos fallen (ej: duplicados)
                errores += len(bwe.details.get("writeErrors", []))
                log.warning(f"BulkWriteError en lote {i//batch_size + 1}: "
                            f"{errores} errores acumulados")
            barra.update(len(lote))

    duracion = time.perf_counter() - inicio
    log.info(f"MongoDB: inserción completada en {duracion:.2f}s "
             f"({errores} errores, {total - errores:,} insertados).")
    return duracion


# ===========================================================================
# CARGA EN POSTGRESQL
# ===========================================================================

def cargar_postgres(
    conn: psycopg2.extensions.connection,
    documentos: list[dict],
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> float:
    """
    Inserta `documentos` en la tabla `orders (id UUID, data JSONB)` de PostgreSQL
    en lotes de `batch_size`. Usa execute_values para rendimiento óptimo.
    Devuelve el tiempo total de inserción en segundos.
    """
    total = len(documentos)
    cur = conn.cursor()
    log.info("Limpiando tabla orders en PostgreSQL...")
    cur.execute("TRUNCATE TABLE orders;")
    conn.commit()
    log.info(f"Insertando {total:,} documentos en PostgreSQL (lotes de {batch_size:,})...")
    inicio = time.perf_counter()

    with tqdm(total=total, unit="doc", desc="PostgreSQL", colour="cyan") as barra:
        for i in range(0, total, batch_size):
            lote = documentos[i : i + batch_size]

            # Construir filas: (UUID, JSON serializado como cadena sin el _id de PyMongo)
            filas = []
            for doc in lote:
                oid = str(doc.get("order_id", uuid.uuid4()))
                d = {k: v for k, v in doc.items() if k != "_id"}
                filas.append((oid, json.dumps(d, default=str)))

            try:
                psycopg2.extras.execute_values(
                    cur,
                    # ON CONFLICT DO NOTHING evita fallos por duplicados en re-ejecuciones
                    "INSERT INTO orders (id, data) VALUES %s ON CONFLICT (id) DO NOTHING",
                    filas,
                    template="(%s, %s::jsonb)",
                    page_size=batch_size,
                )
                conn.commit()
            except psycopg2.Error as e:
                conn.rollback()
                log.error(f"Error PostgreSQL en lote {i//batch_size + 1}: {e}")
                raise

            barra.update(len(lote))

    cur.close()
    duracion = time.perf_counter() - inicio
    log.info(f"PostgreSQL: inserción completada en {duracion:.2f}s.")
    return duracion


# ===========================================================================
# ÍNDICES
# ===========================================================================

def ensure_indexes(coleccion, conn: psycopg2.extensions.connection) -> None:
    """
    Crea índices en MongoDB y PostgreSQL para optimizar las queries del benchmark.
    MongoDB:
      - Índice ascendente en `timestamp`
      - Índice ascendente en `order_id` (único)
    PostgreSQL:
      - Índice GIN sobre la columna JSONB `data` (soporta @>, ?, etc.)
      - Índice B-tree funcional sobre data->>'timestamp' para filtros de fecha
      - Índice B-tree funcional sobre data->>'order_id'
    """
    log.info("Creando índices en MongoDB...")
    try:
        coleccion.create_index([("timestamp", ASCENDING)], name="idx_timestamp")
        coleccion.create_index([("order_id",  ASCENDING)], name="idx_order_id", unique=True)
        log.info("✅ Índices MongoDB creados: idx_timestamp, idx_order_id.")
    except Exception as e:
        log.warning(f"Índice MongoDB ya existe o error: {e}")

    log.info("Creando índices en PostgreSQL...")
    cur = conn.cursor()
    try:
        # GIN para búsquedas JSONB genéricas (containment, key existence)
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_orders_data_gin "
            "ON orders USING GIN (data);"
        )
        # B-tree funcional sobre timestamp para filtros de rango de fecha
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_orders_timestamp "
            "ON orders ((data->>'timestamp'));"
        )
        # B-tree funcional sobre order_id para búsquedas exactas
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_orders_order_id "
            "ON orders ((data->>'order_id'));"
        )
        conn.commit()
        log.info("✅ Índices PostgreSQL creados: GIN, timestamp, order_id.")
    except psycopg2.Error as e:
        conn.rollback()
        log.error(f"Error creando índices en PostgreSQL: {e}")
        raise
    finally:
        cur.close()


# ===========================================================================
# VERIFICACIÓN DE CONTEOS
# ===========================================================================

def verify_counts(
    coleccion,
    conn: psycopg2.extensions.connection,
    expected: int,
) -> bool:
    """
    Verifica que MongoDB y PostgreSQL tengan el mismo número de documentos.
    Compara ambos conteos contra el total esperado `expected`.
    Devuelve True si ambos coinciden, False en caso contrario.
    """
    log.info("Verificando conteos en ambas bases de datos...")

    # Conteo MongoDB
    try:
        mongo_count = coleccion.count_documents({})
    except Exception as e:
        log.error(f"Error al contar en MongoDB: {e}")
        mongo_count = -1

    # Conteo PostgreSQL
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM orders;")
        pg_count = cur.fetchone()[0]
        cur.close()
    except psycopg2.Error as e:
        log.error(f"Error al contar en PostgreSQL: {e}")
        pg_count = -1

    # Reporte
    log.info(f"  Documentos esperados : {expected:>10,}")
    log.info(f"  MongoDB              : {mongo_count:>10,}")
    log.info(f"  PostgreSQL           : {pg_count:>10,}")

    ok = (mongo_count == pg_count == expected)
    if ok:
        log.info("✅ Conteos coinciden en ambas bases de datos.")
    else:
        log.warning("⚠️  Discrepancia en conteos. Revisar errores de inserción.")
    return ok


# ===========================================================================
# LECTURA DEL ARCHIVO JSON LINES
# ===========================================================================

def leer_jsonl(ruta: str) -> list[dict]:
    """
    Lee un archivo JSON Lines (un JSON por línea) y devuelve una lista de dicts.
    Ignora líneas vacías y muestra progreso por líneas.
    """
    ruta_path = Path(ruta)
    if not ruta_path.exists():
        raise FileNotFoundError(
            f"Archivo no encontrado: {ruta}\n"
            "Ejecuta primero synthetic_data_generator.py para generar orders.json."
        )

    total_bytes = ruta_path.stat().st_size
    log.info(f"Leyendo {ruta} ({total_bytes / 1_048_576:.1f} MB)...")

    documentos = []
    with open(ruta_path, "r", encoding="utf-8") as f:
        for num_linea, linea in enumerate(f, start=1):
            linea = linea.strip()
            if not linea:
                continue
            try:
                documentos.append(json.loads(linea))
            except json.JSONDecodeError as e:
                log.warning(f"Línea {num_linea} inválida (ignorada): {e}")

    log.info(f"✅ {len(documentos):,} documentos leídos de {ruta}.")
    return documentos


# ===========================================================================
# PUNTO DE ENTRADA PRINCIPAL
# ===========================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Carga datos sintéticos en MongoDB y PostgreSQL para el benchmark."
    )
    parser.add_argument(
        "--file",
        default=DEFAULT_FILE,
        help=f"Ruta al archivo JSON Lines de entrada (default: {DEFAULT_FILE})",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help=f"Tamaño de lote para inserciones (default: {DEFAULT_BATCH_SIZE})",
    )
    parser.add_argument(
        "--skip-mongo",
        action="store_true",
        help="Omite la carga en MongoDB",
    )
    parser.add_argument(
        "--skip-pg",
        action="store_true",
        help="Omite la carga en PostgreSQL",
    )
    parser.add_argument(
        "--no-indexes",
        action="store_true",
        help="No crea índices al finalizar la carga",
    )
    args = parser.parse_args()

    # -----------------------------------------------------------------------
    # 1. Leer documentos desde el archivo JSON Lines
    # -----------------------------------------------------------------------
    documentos = leer_jsonl(args.file)
    if not documentos:
        log.error("El archivo está vacío. Nada que cargar.")
        sys.exit(1)

    tiempos = {}

    # -----------------------------------------------------------------------
    # 2. Carga en MongoDB
    # -----------------------------------------------------------------------
    mongo_cliente = None
    mongo_coleccion = None

    if not args.skip_mongo:
        mongo_cliente = conectar_mongo(MONGO_URI)
        db_mongo = mongo_cliente.get_default_database()
        mongo_coleccion = db_mongo["orders"]
        tiempos["mongodb"] = cargar_mongo(mongo_coleccion, documentos, args.batch_size)
    else:
        log.info("MongoDB omitido (--skip-mongo).")

    # -----------------------------------------------------------------------
    # 3. Carga en PostgreSQL
    # -----------------------------------------------------------------------
    pg_conn = None

    if not args.skip_pg:
        pg_conn = conectar_postgres()
        tiempos["postgresql"] = cargar_postgres(pg_conn, documentos, args.batch_size)
    else:
        log.info("PostgreSQL omitido (--skip-pg).")

    # -----------------------------------------------------------------------
    # 4. Crear índices en ambas bases de datos
    # -----------------------------------------------------------------------
    if not args.no_indexes and mongo_coleccion is not None and pg_conn is not None:
        ensure_indexes(mongo_coleccion, pg_conn)
    elif args.no_indexes:
        log.info("Creación de índices omitida (--no-indexes).")

    # -----------------------------------------------------------------------
    # 5. Verificar conteos
    # -----------------------------------------------------------------------
    if mongo_coleccion is not None and pg_conn is not None:
        verify_counts(mongo_coleccion, pg_conn, expected=len(documentos))

    # -----------------------------------------------------------------------
    # 6. Resumen final
    # -----------------------------------------------------------------------
    log.info("=" * 60)
    log.info("RESUMEN DE CARGA")
    log.info("=" * 60)
    log.info(f"  Total documentos : {len(documentos):,}")
    for motor, seg in tiempos.items():
        throughput = len(documentos) / seg if seg > 0 else 0
        log.info(f"  {motor:<12}: {seg:.2f}s  ({throughput:,.0f} docs/s)")
    log.info("=" * 60)

    # -----------------------------------------------------------------------
    # 7. Cierre de conexiones
    # -----------------------------------------------------------------------
    if mongo_cliente:
        mongo_cliente.close()
    if pg_conn:
        pg_conn.close()

    log.info("✅ Carga completada. ¡Listo para el benchmark!")


if __name__ == "__main__":
    main()
