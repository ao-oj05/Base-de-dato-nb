# noche.ps1 — orquestador nocturno. Ejecutar en una ventana de PowerShell NUEVA (no en la que corre la pasada 2).
# Qué hace: espera a que termine la pasada en curso → completa las pasadas 2 y 3 si hay tiempo → planes de ejecución → consolidación
#           (solo pasadas completas) → validación → M3 → tablas/figuras → crea results/ALL_DONE.
# Uso:  .\noche.ps1 -Cutoff "2026-12-06 06:00"      (a esa hora se corta cualquier medición pendiente)
param([string]$Cutoff = "2026-12-06 06:00", [int]$Warmup = 20, [int]$Measure = 90, [int]$Cooldown = 20, [int]$Timeout = 120)
$cut = [datetime]$Cutoff
function Compose { if (Get-Command docker-compose -ErrorAction SilentlyContinue) { & docker-compose @args } else { & docker compose @args } }
function Log($m) { "$(Get-Date -Format s)  $m" | Tee-Object -FilePath results/noche.log -Append }
function Procs { Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and $_.Name -match 'python|^py\.|powershell|pwsh' -and $_.CommandLine -match 'benchmark_runner\.py|run_pass\.ps1' } }
# "Ocupado" = hay un runner/run_pass vivo O hay contenedores de BD de la matriz arriba (cubre el hueco entre perfiles).
function Busy { if (Procs) { return $true }; return [bool]((docker ps --format '{{.Names}}') -match 'benchmark_mongo|benchmark_postgres') }
function Kill-All { Procs | ForEach-Object { taskkill /PID $_.ProcessId /T /F | Out-Null }; foreach ($p in "baseline","medium","severe") { Compose --profile $p down | Out-Null } }
New-Item -ItemType Directory -Force -Path results | Out-Null
Remove-Item results/ALL_DONE -ErrorAction SilentlyContinue

Log "Esperando a que termine la pasada en curso (corte: $cut)"
$idle = 0   # se exigen 4 sondeos seguidos (2 min) sin actividad para dar por terminada la pasada
while ($idle -lt 4) {
    if ((Get-Date) -gt $cut) { Log "Corte alcanzado: se detiene la pasada en curso"; Kill-All; break }
    if (Busy) { $idle = 0 } else { $idle++ }
    Start-Sleep 30
}

foreach ($run in 2, 3) {
    py consolidate.py --is-complete $run; if ($LASTEXITCODE -eq 0) { Log "Pasada $run ya completa"; continue }
    $est = [double](py consolidate.py --estimate-pass-hours); $left = ($cut - (Get-Date)).TotalHours
    if ($left -lt $est) { Log "Pasada $run omitida: faltan $([math]::Round($left,1)) h y se estiman $est h"; continue }
    Log "Iniciando pasada $run (estimado $est h; margen $([math]::Round($left,1)) h)"
    $p = Start-Process powershell -PassThru -NoNewWindow -ArgumentList @("-NoProfile","-ExecutionPolicy","Bypass","-File","run_pass.ps1","-Run",$run,"-Warmup",$Warmup,"-Measure",$Measure,"-Cooldown",$Cooldown,"-Timeout",$Timeout) `
        -RedirectStandardOutput "results/run_pass$run.log" -RedirectStandardError "results/run_pass${run}_err.log"
    $ms = [int][math]::Max(1000, ($cut - (Get-Date)).TotalMilliseconds)
    if (-not $p.WaitForExit($ms)) { Log "Corte alcanzado durante la pasada ${run}: se detiene"; Kill-All } else { Log "Pasada $run terminó" }
}

Log "Consolidando (solo pasadas completas)"
py consolidate.py *>> results/noche.log
Log "Capturando planes de ejecución con el equipo en reposo"
Compose --profile baseline up -d; Start-Sleep 60
py -c "import benchmark_runner as b; b.capture_explain('results/logs')" *>> results/noche.log
Compose --profile baseline down
$m = Get-Content results/measure_s.txt
py validate_csv.py results/measurements_consolidated.csv --measure $m *> results/validacion_final.txt
py compute_m3.py --csv results/measurements_consolidated.csv --details-glob "results/*_details.jsonl" *>> results/noche.log
py report_generator.py --input results/measurements_consolidated.csv --output-dir analysis/output *>> results/noche.log
Log "Fin"
(Get-Content results/ALCANCE.txt) + "Finalizado: $(Get-Date -Format s)" | Set-Content results/ALL_DONE
