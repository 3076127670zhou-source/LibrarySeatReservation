param(
    [int]$Port = 5003,
    [switch]$OpenBrowser,
    [switch]$Stop
)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$appPath = Join-Path $PSScriptRoot 'app.py'
$workDirectory = Join-Path $PSScriptRoot '_work'
$serviceUrl = "http://127.0.0.1:$Port"
New-Item -ItemType Directory -Path $workDirectory -Force | Out-Null

function Test-LibraryResponse {
    try {
        $response = Invoke-WebRequest -Uri "$serviceUrl/api/meta" -UseBasicParsing -TimeoutSec 2
        $metadata = $response.Content | ConvertFrom-Json
        return $response.StatusCode -eq 200 -and $metadata.slots.Count -eq 3 -and $metadata.timezone -eq 'Asia/Shanghai (UTC+8)'
    } catch {
        return $false
    }
}

function Get-LibraryProcess {
    $listeners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    if ($listeners.Count -eq 0) { return $null }
    $listenerProcessId = $listeners[0].OwningProcess
    $candidateProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $listenerProcessId"
    if ($candidateProcess.Name -ne 'python.exe' -or $candidateProcess.CommandLine -notmatch [regex]::Escape($appPath)) {
        throw "Port $Port is being used by another application. Choose another port with -Port."
    }
    return $candidateProcess
}

if ($Stop) {
    $serviceProcess = Get-LibraryProcess
    if ($serviceProcess) {
        Stop-Process -Id $serviceProcess.ProcessId -ErrorAction Stop
        Wait-Process -Id $serviceProcess.ProcessId -Timeout 10 -ErrorAction SilentlyContinue
    }
    Write-Host "Library service stopped on port $Port."
    exit 0
}

if (Test-LibraryResponse) {
    Write-Host "Library service is ready at $serviceUrl" -ForegroundColor Green
    if ($OpenBrowser) { Start-Process -FilePath $serviceUrl }
    exit 0
}

$serviceProcess = Get-LibraryProcess
if ($serviceProcess) {
    Write-Host 'Restarting the unresponsive library service.'
    Stop-Process -Id $serviceProcess.ProcessId -ErrorAction Stop
    Wait-Process -Id $serviceProcess.ProcessId -Timeout 10 -ErrorAction SilentlyContinue
}

$pythonCandidates = @((Join-Path $PSScriptRoot '.venv\Scripts\python.exe'))
$installedPython = Get-Command python.exe -ErrorAction SilentlyContinue
if ($installedPython -and $installedPython.Source -notlike '*\Microsoft\WindowsApps\*') {
    $pythonCandidates += $installedPython.Source
}
$runtimeDirectories = Get-ChildItem -LiteralPath 'C:\Program Files\WindowsApps' -Directory -Filter 'OpenAI.CodexPrimaryRuntime*' -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending
foreach ($runtimeDirectory in $runtimeDirectories) {
    $pythonCandidates += Join-Path $runtimeDirectory.FullName 'dependencies\python\python.exe'
}
$pythonExecutable = $null
foreach ($candidate in $pythonCandidates) {
    if (Test-Path -LiteralPath $candidate) {
        & $candidate -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'
        if ($LASTEXITCODE -eq 0) {
            $pythonExecutable = $candidate
            break
        }
    }
}
if (-not $pythonExecutable) {
    throw 'Python 3.10+ was not found. Install Python, add it to PATH, then run Start.bat again.'
}
if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'vendor\flask\__init__.py'))) {
    & $pythonExecutable -m pip install --target (Join-Path $PSScriptRoot 'vendor') -r (Join-Path $PSScriptRoot 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
}
$arguments = @('-u', ('"' + $appPath + '"'), '--port', [string]$Port)
$startedProcess = Start-Process -FilePath $pythonExecutable -ArgumentList $arguments -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $workDirectory "server-$Port.out.log") -RedirectStandardError (Join-Path $workDirectory "server-$Port.err.log")

$ready = $false
$deadline = (Get-Date).AddSeconds(20)
while ((Get-Date) -lt $deadline) {
    if ($startedProcess.HasExited) { break }
    if (Test-LibraryResponse) {
        $ready = $true
        break
    }
    Start-Sleep -Milliseconds 250
}
if (-not $ready) {
    throw "The service did not become ready. See _work/server-$Port.err.log."
}
Write-Host "Library service is ready at $serviceUrl" -ForegroundColor Green
Write-Host 'Student: student01    Administrator: admin    Password: Study2026!'
Write-Host 'The service runs in the background. Use Stop.bat to stop it.'
if ($OpenBrowser) { Start-Process -FilePath $serviceUrl }
