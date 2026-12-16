# Launch the dashboard (monitor tab + AI assistant tab).
# ASCII-only literals on purpose: Windows PowerShell 5.1 reads BOM-less .ps1
# files as ANSI and would mangle non-ASCII paths.
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot

Write-Host "AI assistant home: $root"

$py = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $py) {
    $launcher = (Get-Command py -ErrorAction SilentlyContinue).Source
    if ($launcher) { $py = $launcher; $pyArgs = @('-3') }
}
if (-not $py) {
    Write-Host "ERROR: Python not found. Install Python 3.11+ and retry." -ForegroundColor Red
    exit 1
}
if (-not $pyArgs) { $pyArgs = @() }

$env:AI_ASSISTANT_HOME = $root
$vendor = Join-Path $root 'vendor'
if (Test-Path $vendor) { $env:PYTHONPATH = $vendor }

$gui = Join-Path $root 'integration\dashboard_ai.py'
if (-not (Test-Path $gui)) {
    Write-Host "ERROR: missing $gui" -ForegroundColor Red
    exit 2
}

Write-Host "Starting dashboard..."
& $py @pyArgs $gui
