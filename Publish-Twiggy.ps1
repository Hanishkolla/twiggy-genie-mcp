# Run from a fresh extraction after the brief has unlocked.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Invoke-CheckedCommand {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program stopped with exit code $LASTEXITCODE" }
}
Get-Command git, gh | Out-Null
if (Test-Path .git) { throw "Use a fresh extraction to avoid publishing an existing repository's history." }
gh auth status
if ($LASTEXITCODE -ne 0) { Invoke-CheckedCommand gh @('auth','login','--web','--git-protocol','https') }
Invoke-CheckedCommand gh @('auth','setup-git')
$login = gh api user --jq '.login'
if (!$login) { throw 'Sign in with GitHub CLI first.' }
$repo = "$login/twiggy-genie-mcp-$(Get-Date -Format yyyyMMddHHmmss)"
Invoke-CheckedCommand git @('init','-b','main')
Invoke-CheckedCommand git @('config','user.name',"$login")
Invoke-CheckedCommand git @('config','user.email',"$login@users.noreply.github.com")
$files = Get-Content -LiteralPath 'release.sha256'
foreach ($line in $files) {
    $expected,$file = $line -split '  ',2
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash -ne $expected) { throw "Unexpected change to $file. Review before publishing." }
    Invoke-CheckedCommand git @('add','--',$file)
}
Invoke-CheckedCommand git @('add','--','release.sha256')
Invoke-CheckedCommand git @('commit','-m','Build Twiggy Genie ordering, MCP tools and evaluation suite')
Invoke-CheckedCommand gh @('repo','create',$repo,'--public','--source=.','--remote=origin','--push')
Invoke-CheckedCommand gh @('repo','view',$repo,'--json','url,visibility,createdAt')
Write-Host "Deploy from https://dashboard.render.com/blueprint/new?repo=https://github.com/$repo"
Write-Host "After deployment, run .\Verify-Twiggy.ps1 -Url https://YOUR-HOST"
