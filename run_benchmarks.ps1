<#
.SYNOPSIS
    run_benchmarks.ps1 — Automatización de la matriz de benchmark en PowerShell
    MongoDB vs PostgreSQL JSONB (IT2iD)
.DESCRIPTION
    Ejecuta la matriz de 36 celdas bajo perfiles de contención Docker cgroups v2.
.PARAMETER Profile
    Perfil a ejecutar: 'baseline', 'medium', 'severe', o 'all' (por defecto).
#>
param (
    [ValidateSet("baseline", "medium", "severe", "all")]
    [string]$Profile = "all",
    [int]$Runs = 3,
    [string]$PythonExe = "py"
)

$ErrorActionPreference = "Stop"

# Detectar ejecutable de Python
if (-not (Get-Command $PythonExe -ErrorAction SilentlyContinue)) {
    if (Test-Path "C:\Users\Jacqueline\AppData\Local\Programs\Python\Python312\python.exe") {
        $PythonExe = "C:\Users\Jacqueline\AppData\Local\Programs\Python\Python312\python.exe"
    } elseif (Test-Path "C:\Users\Jacqueline\AppData\Local\Programs\Python\Python313\python.exe") {
        $PythonExe = "C:\Users\Jacqueline\AppData\Local\Programs\Python\Python313\python.exe"
    } else {
        $PythonExe = "python"
    }
}

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "  BENCHMARK AUTOMATION (PowerShell) — IT2iD" -ForegroundColor Cyan
Write-Host "  Python: $PythonExe" -ForegroundColor Yellow
Write-Host "  Perfil objetivo: $Profile" -ForegroundColor Yellow
Write-Host "==========================================================" -ForegroundColor Cyan

$ResultsDir = Join-Path $PSScriptRoot "results"
if (-not (Test-Path $ResultsDir)) {
    New-Item -ItemType Directory -Path $ResultsDir | Out-Null
}

$ProfilesToRun = @()
if ($Profile -eq "all") {
    $ProfilesToRun = @("baseline", "medium", "severe")
} else {
    $ProfilesToRun = @($Profile)
}

foreach ($p in $ProfilesToRun) {
    Write-Host "`n>>> [1/4] Levantando contenedores para perfil: $p..." -ForegroundColor Green
    docker-compose --profile $p up -d

    Write-Host ">>> [2/4] Esperando inicialización de servicios (30s)..." -ForegroundColor Yellow
    Start-Sleep -Seconds 30

    $OutCsv = Join-Path $ResultsDir "results_$p.csv"
    Write-Host ">>> [3/4] Ejecutando benchmark runner ($Runs repeticiones)..." -ForegroundColor Green
    & $PythonExe benchmark_runner.py --profile $p --runs $Runs --output $OutCsv

    Write-Host ">>> [4/4] Bajando contenedores del perfil $p..." -ForegroundColor Magenta
    docker-compose --profile $p down
}

Write-Host "`n>>> Consolidando resultados y generando reporte final..." -ForegroundColor Cyan
$ConsolidatedCsv = Join-Path $ResultsDir "measurements_consolidated.csv"
& $PythonExe -c @"
import pandas as pd, glob, os
files = glob.glob('$($ResultsDir.Replace('\', '/'))/results_*.csv')
if files:
    df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    df.to_csv('$($ConsolidatedCsv.Replace('\', '/'))', index=False)
    print(f'Consolidado exitoso: {len(df)} registros en measurements_consolidated.csv')
"@

# Generar análisis gráfico y reporte markdown
& $PythonExe analysis/report_generator.py --input $ConsolidatedCsv --output-dir analysis/output

Write-Host "`n==========================================================" -ForegroundColor Green
Write-Host "  BENCHMARK COMPLETADO EXITOSAMENTE" -ForegroundColor Green
Write-Host "  Reporte generado en: benchmark/analysis/output/reporte_benchmark.md" -ForegroundColor White
Write-Host "==========================================================" -ForegroundColor Green

