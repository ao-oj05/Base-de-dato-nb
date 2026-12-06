# Una "pasada" = repetición N de TODA la matriz (3 perfiles). Hacer pasada 1 completa antes de la 2 deja siempre datos balanceados.
# Uso:  .\run_pass.ps1 -Run 1 [-Warmup 20 -Measure 90 -Cooldown 20 -Timeout 120]
param([int]$Run = 1, [int]$Warmup = 20, [int]$Measure = 90, [int]$Cooldown = 20, [int]$Timeout = 120)
$ErrorActionPreference = "Stop"
function Compose { if (Get-Command docker-compose -ErrorAction SilentlyContinue) { & docker-compose @args } else { & docker compose @args } }
New-Item -ItemType Directory -Force -Path results | Out-Null
# Telemetría siempre arriba
Compose up -d cadvisor prometheus node_exporter
foreach ($p in "baseline","medium","severe") {
  Compose --profile $p up -d
  Start-Sleep -Seconds 40
  py benchmark_runner.py --profile $p --run-numbers $Run --warmup $Warmup --measure $Measure --cooldown $Cooldown `
     --timeout $Timeout --output "results/results_${p}_r$Run.csv"
  Compose --profile $p down
}
py consolidate.py
$m = Get-Content results/measure_s.txt
py validate_csv.py results/measurements_consolidated.csv --measure $m
