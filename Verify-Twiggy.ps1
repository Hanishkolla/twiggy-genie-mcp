param([Parameter(Mandatory=$true)][string]$Url)
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$Url=$Url.TrimEnd('/')
if ($Url -notmatch '^https://[a-zA-Z0-9.-]+$') { throw 'Use an HTTPS origin without /mcp.' }
$PythonCommand = if (Test-Path '.venv\Scripts\python.exe') { '.venv\Scripts\python.exe' } else { 'python' }
Invoke-RestMethod -Uri "$Url/healthz" -TimeoutSec 120
& $PythonCommand scripts/smoke_mcp.py --base $Url
if ($LASTEXITCODE -ne 0) { throw 'MCP verification failed.' }
gh variable set TWIGGY_URL --body $Url
if ($LASTEXITCODE -ne 0) { throw 'Could not configure GitHub Actions monitoring.' }
gh repo view --json url,visibility,createdAt
Write-Host "Genie $Url"
Write-Host "MCP $Url/mcp"
Write-Host "Test tokens $Url/api/eval/token"
