# Builds a static snapshot of the dashboard and publishes it to Cloudflare Workers.
# Run ONLY after you have logged in yourself (`npx wrangler login`) and decided the domain.
# Put the snapshot behind Cloudflare Access (see README.md) because it is your private KB.
param([switch]$Yes)
$ErrorActionPreference = "Stop"
$root = Resolve-Path "$PSScriptRoot\..\.."
if (-not $Yes) {
  Write-Host "This publishes a snapshot of your knowledge base to Cloudflare Workers (see deploy/cloudflare/wrangler.jsonc for the hostname)."
  if ((Read-Host "Type 'deploy' to continue") -ne "deploy") { exit 1 }
}
$wrangler = "$PSScriptRoot\wrangler.jsonc"
if (-not (Test-Path $wrangler)) {
  Write-Error "First copy deploy\cloudflare\wrangler.example.jsonc to wrangler.jsonc (it is git-ignored) and put your own hostname in it."; exit 1
}
if (Select-String -Path $wrangler -Pattern "example.com" -Quiet) {
  Write-Error "Edit deploy/cloudflare/wrangler.jsonc first: replace chimera.example.com with your own hostname."; exit 1
}
function Step($what, [scriptblock]$cmd) {
  Write-Host "==> $what"
  & $cmd
  if ($LASTEXITCODE -ne 0) { Write-Error "$what failed (exit $LASTEXITCODE). Nothing was deployed."; exit 1 }
}
Push-Location $root
$chimera = Join-Path $root ".venv\Scripts\chimera.exe"
if (-not (Test-Path $chimera)) { Write-Error "Chimera is not set up yet. Run scripts\setup.ps1 first."; exit 1 }
Step "Export snapshot data" { & $chimera export-site --out web/public/export }
Push-Location web
Step "Install web dependencies" { pnpm install }
Step "Build static site" { pnpm build:static }
Pop-Location
if (-not (Test-Path web/out/index.html)) { Write-Error "web/out was not built."; exit 1 }
Copy-Item deploy/cloudflare/_headers web/out/_headers -Force
Step "Deploy to Cloudflare" { npx wrangler deploy --config deploy/cloudflare/wrangler.jsonc }
Pop-Location
