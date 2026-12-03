#!/usr/bin/env bash
# ==============================================================================
# run_benchmarks.sh — Automatización de la matriz completa de benchmark
# MongoDB vs PostgreSQL JSONB — 36 celdas × 3 repeticiones
# ==============================================================================
# Uso:
#   bash run_benchmarks.sh [baseline|medium|severe|all]
#
# Argumentos:
#   baseline  — Ejecuta solo el perfil baseline (recursos sin restricción)
#   medium    — Ejecuta solo el perfil medium (restricción moderada)
#   severe    — Ejecuta solo el perfil severe (restricción agresiva)
#   all       — Ejecuta los tres perfiles en secuencia (valor por defecto)
#
# Requisitos:
#   - Docker y Docker Compose instalados y en PATH
#   - Python 3 con dependencias de requirements.txt instaladas
#   - benchmark_runner.py presente en el directorio actual
#
# Salida:
#   ./results/results_<perfil>.csv    — Resultados por perfil
#   ./results/measurements_consolidated.csv — Todos los perfiles consolidados
# ==============================================================================

# ------------------------------------------------------------------------------
# Modo estricto: aborta ante cualquier error, variable no definida o fallo en pipe
# ------------------------------------------------------------------------------
set -euo pipefail

# ------------------------------------------------------------------------------
# Variables de configuración
# ------------------------------------------------------------------------------
PROFILE="${1:-all}"                   # Perfil recibido como argumento o "all"
PYTHON="${PYTHON:-python3}"           # Intérprete Python (sobreescribible con env)
RESULTS_DIR="./results"              # Directorio de salida para CSVs
COMPOSE_FILE="docker-compose.yml"    # Archivo Docker Compose a usar
HEALTH_WAIT=30                        # Segundos a esperar tras levantar contenedores
LOG_FILE="${RESULTS_DIR}/run_$(date +%Y%m%d_%H%M%S).log"

# Colores para mensajes de consola (solo si el terminal los soporta)
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'  # Sin color (reset)

# ------------------------------------------------------------------------------
# Funciones auxiliares
# ------------------------------------------------------------------------------

log_info()    { echo -e "${GREEN}[INFO]${NC}  $*" | tee -a "$LOG_FILE"; }
log_warn()    { echo -e "${YELLOW}[WARN]${NC}  $*" | tee -a "$LOG_FILE"; }
log_error()   { echo -e "${RED}[ERROR]${NC} $*" | tee -a "$LOG_FILE" >&2; }
log_section() { echo -e "\n${BOLD}${CYAN}===========================================${NC}"; \
                echo -e "${BOLD}${CYAN}  $*${NC}"; \
                echo -e "${BOLD}${CYAN}===========================================${NC}" | tee -a "$LOG_FILE"; }

# Verificar que un comando esté disponible en PATH
require_command() {
    local cmd="$1"
    if ! command -v "$cmd" &>/dev/null; then
        log_error "Comando requerido no encontrado: '$cmd'. Instálalo antes de continuar."
        exit 1
    fi
}

# Verificar que un archivo exista
require_file() {
    local archivo="$1"
    if [ ! -f "$archivo" ]; then
        log_error "Archivo requerido no encontrado: '$archivo'."
        exit 1
    fi
}

# Esperar a que MongoDB esté listo (health check)
wait_mongo() {
    local max_intentos=30
    log_info "Esperando a que MongoDB esté listo..."
    for i in $(seq 1 "$max_intentos"); do
        if docker exec benchmark-mongo mongosh --quiet --eval "db.adminCommand('ping').ok" &>/dev/null 2>&1; then
            log_info "✅ MongoDB listo (intento $i)."
            return 0
        fi
        sleep 2
    done
    log_error "MongoDB no respondió tras $((max_intentos * 2))s."
    return 1
}

# Esperar a que PostgreSQL esté listo (health check)
wait_postgres() {
    local max_intentos=30
    log_info "Esperando a que PostgreSQL esté listo..."
    for i in $(seq 1 "$max_intentos"); do
        if docker exec benchmark-postgres pg_isready -U benchuser -d benchmark &>/dev/null 2>&1; then
            log_info "✅ PostgreSQL listo (intento $i)."
            return 0
        fi
        sleep 2
    done
    log_error "PostgreSQL no respondió tras $((max_intentos * 2))s."
    return 1
}

# Teardown seguro: baja contenedores sin abortar si ya estaban parados
teardown_profile() {
    local perfil="$1"
    log_info "Deteniendo contenedores del perfil '$perfil'..."
    docker compose --profile "$perfil" down --remove-orphans 2>>"$LOG_FILE" || true
    log_info "Contenedores detenidos."
}

# ------------------------------------------------------------------------------
# Validaciones previas
# ------------------------------------------------------------------------------
log_section "Verificaciones previas"

require_command docker
require_command "$PYTHON"
require_file "$COMPOSE_FILE"
require_file "benchmark_runner.py"

# Verificar que Docker Compose esté disponible (plugin v2 o comando independiente)
if ! docker compose version &>/dev/null 2>&1; then
    log_error "Docker Compose no está disponible. Instala el plugin 'docker compose' v2."
    exit 1
fi

log_info "Docker:           $(docker --version)"
log_info "Docker Compose:   $(docker compose version --short)"
log_info "Python:           $("$PYTHON" --version)"

# Crear directorio de resultados
mkdir -p "$RESULTS_DIR"
log_info "Directorio de resultados: $RESULTS_DIR"
log_info "Log de ejecución:         $LOG_FILE"

# Validar el argumento de perfil
PERFILES_VALIDOS=("baseline" "medium" "severe" "all")
PERFIL_VALIDO=false
for p in "${PERFILES_VALIDOS[@]}"; do
    if [ "$PROFILE" = "$p" ]; then
        PERFIL_VALIDO=true
        break
    fi
done

if [ "$PERFIL_VALIDO" = false ]; then
    log_error "Perfil inválido: '$PROFILE'. Válidos: baseline | medium | severe | all"
    exit 1
fi

# ------------------------------------------------------------------------------
# Determinar qué perfiles ejecutar
# ------------------------------------------------------------------------------
if [ "$PROFILE" = "all" ]; then
    perfiles=("baseline" "medium" "severe")
else
    perfiles=("$PROFILE")
fi

log_info "Perfiles a ejecutar: ${perfiles[*]}"

# ------------------------------------------------------------------------------
# Marca de tiempo de inicio global
# ------------------------------------------------------------------------------
INICIO_GLOBAL=$(date +%s)

# ==============================================================================
# BUCLE PRINCIPAL — Ejecutar cada perfil
# ==============================================================================
for perfil in "${perfiles[@]}"; do

    log_section "Iniciando perfil: $perfil"
    INICIO_PERFIL=$(date +%s)

    # --------------------------------------------------------------------------
    # PASO 1: Teardown preventivo (limpia estado anterior del mismo perfil)
    # --------------------------------------------------------------------------
    log_info "Limpiando estado previo del perfil '$perfil'..."
    teardown_profile "$perfil"

    # --------------------------------------------------------------------------
    # PASO 2: Levantar contenedores con el perfil indicado
    # --------------------------------------------------------------------------
    log_info "Levantando contenedores con el perfil '$perfil'..."
    if ! docker compose --profile "$perfil" up -d 2>>"$LOG_FILE"; then
        log_error "Falló el levantamiento de contenedores para el perfil '$perfil'."
        teardown_profile "$perfil"
        continue  # Intentar con el siguiente perfil en lugar de abortar todo
    fi
    log_info "Contenedores levantados."

    # --------------------------------------------------------------------------
    # PASO 3: Esperar health checks reales (más robusto que sleep fijo)
    # --------------------------------------------------------------------------
    if ! wait_mongo; then
        log_error "MongoDB no está listo. Abortando perfil '$perfil'."
        teardown_profile "$perfil"
        continue
    fi

    if ! wait_postgres; then
        log_error "PostgreSQL no está listo. Abortando perfil '$perfil'."
        teardown_profile "$perfil"
        continue
    fi

    # Espera adicional para estabilización de servicios de telemetría
    log_info "Esperando ${HEALTH_WAIT}s adicionales para estabilización..."
    sleep "$HEALTH_WAIT"

    # --------------------------------------------------------------------------
    # PASO 4: Ejecutar el benchmark para este perfil
    # --------------------------------------------------------------------------
    OUTPUT_CSV="${RESULTS_DIR}/results_${perfil}.csv"
    log_info "Ejecutando benchmark_runner.py para perfil '$perfil'..."
    log_info "Salida CSV: $OUTPUT_CSV"

    if ! "$PYTHON" benchmark_runner.py \
            --profile "$perfil" \
            --output  "$OUTPUT_CSV" \
            2>>"$LOG_FILE"; then
        log_warn "benchmark_runner.py finalizó con errores en el perfil '$perfil'."
        log_warn "Los resultados parciales pueden estar en $OUTPUT_CSV."
    else
        log_info "✅ Benchmark completado para el perfil '$perfil'."
    fi

    # --------------------------------------------------------------------------
    # PASO 5: Teardown del perfil
    # --------------------------------------------------------------------------
    teardown_profile "$perfil"

    # Tiempo del perfil
    FIN_PERFIL=$(date +%s)
    DURACION_PERFIL=$((FIN_PERFIL - INICIO_PERFIL))
    log_info "Perfil '$perfil' completado en ${DURACION_PERFIL}s."
    log_info "Resultados en: $OUTPUT_CSV"

done

# ==============================================================================
# CONSOLIDACIÓN DE RESULTADOS
# ==============================================================================
log_section "Consolidando resultados"

"$PYTHON" - <<'EOF'
import pandas as pd
import glob
import os
import sys

archivos = glob.glob("./results/results_*.csv")

if not archivos:
    print("No se encontraron archivos CSV para consolidar.")
    sys.exit(0)

print(f"Archivos a consolidar: {len(archivos)}")
for f in archivos:
    print(f"  - {f}")

try:
    dfs = []
    for f in archivos:
        df = pd.read_csv(f)
        # Agregar columna de perfil si no existe (inferida del nombre de archivo)
        if "profile" not in df.columns:
            perfil = os.path.basename(f).replace("results_", "").replace(".csv", "")
            df["profile"] = perfil
        dfs.append(df)

    df_total = pd.concat(dfs, ignore_index=True)
    salida = "./results/measurements_consolidated.csv"
    df_total.to_csv(salida, index=False)

    print(f"\n✅ Consolidado: {len(df_total):,} filas en {salida}")
    print(f"   Columnas: {list(df_total.columns)}")

    # Resumen rápido por perfil y motor
    if {"profile", "engine", "latency_ms"}.issubset(df_total.columns):
        print("\nResumen por perfil y motor (latencia media en ms):")
        resumen = df_total.groupby(["profile", "engine"])["latency_ms"].mean().round(2)
        print(resumen.to_string())

except Exception as e:
    print(f"Error al consolidar: {e}", file=sys.stderr)
    sys.exit(1)
EOF

# ==============================================================================
# RESUMEN FINAL
# ==============================================================================
FIN_GLOBAL=$(date +%s)
DURACION_GLOBAL=$((FIN_GLOBAL - INICIO_GLOBAL))
MINUTOS=$((DURACION_GLOBAL / 60))
SEGUNDOS=$((DURACION_GLOBAL % 60))

log_section "¡Benchmark completo!"
log_info "Perfiles ejecutados   : ${perfiles[*]}"
log_info "Tiempo total          : ${MINUTOS}m ${SEGUNDOS}s"
log_info "Directorio resultados : $RESULTS_DIR"
log_info "Log completo          : $LOG_FILE"
echo ""
log_info "Ver resultados consolidados en: ${RESULTS_DIR}/measurements_consolidated.csv"
