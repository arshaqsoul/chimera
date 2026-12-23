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
# Start clean: files left by earlier exports would be uploaded and count toward Cloudflare's file limit.
if (Test-Path web/public/export) { Remove-Item web/public/export -Recurse -Force }
Step "Export snapshot data (every profile)" { & $chimera export-site --all-profiles --out web/public/export }
$manifest = Get-Content web/public/export/profiles.json -Raw | ConvertFrom-Json
$slugs = @($manifest.profiles | ForEach-Object { $_.slug })
# The paper and search shards are large: hold them outside web/public so each build does not copy them.
$shards = Join-Path $root "web\.shards"
if (Test-Path $shards) { Remove-Item $shards -Recurse -Force }
foreach ($slug in $slugs) {
  New-Item -ItemType Directory (Join-Path $shards $slug) -Force | Out-Null
  Move-Item "web/public/export/$slug/p", "web/public/export/$slug/s" (Join-Path $shards $slug)
}
Push-Location web
Step "Install web dependencies" { pnpm install }
# One static build per profile, each served under /<slug>/ (a static site cannot switch data client-side).
$dist = Join-Path $root "web\out-profiles"
if (Test-Path $dist) { Remove-Item $dist -Recurse -Force }
New-Item -ItemType Directory $dist | Out-Null
foreach ($slug in $slugs) {
  $env:STATIC_EXPORT = "1"; $env:NEXT_PUBLIC_CHIMERA_STATIC = "1"
  $env:NEXT_PUBLIC_BASE_PATH = "/$slug"; $env:NEXT_PUBLIC_CHIMERA_PROFILE = $slug
  $env:NEXT_PUBLIC_CHIMERA_DATA_URL = "/export/$slug"; $env:CHIMERA_DATA_URL = "/export/$slug"
  if (Test-Path out) { Remove-Item out -Recurse -Force }
  Step "Build static site for profile '$slug'" { pnpm exec next build }
  $target = Join-Path $dist $slug
  Copy-Item out $target -Recurse
  Remove-Item (Join-Path $target "export") -Recurse -Force -ErrorAction SilentlyContinue  # shared copy goes to the site root
  # Topic artwork is referenced as /art/<id> (not basePath-aware), so keep one copy at the site root too.
  if (-not (Test-Path (Join-Path $dist "art"))) { Copy-Item (Join-Path $target "art") (Join-Path $dist "art") -Recurse }
}
Remove-Item Env:STATIC_EXPORT, Env:NEXT_PUBLIC_CHIMERA_STATIC, Env:NEXT_PUBLIC_BASE_PATH, Env:NEXT_PUBLIC_CHIMERA_PROFILE, Env:NEXT_PUBLIC_CHIMERA_DATA_URL, Env:CHIMERA_DATA_URL
Pop-Location
Copy-Item web/public/export (Join-Path $dist "export") -Recurse
foreach ($slug in $slugs) { Move-Item (Join-Path $shards "$slug\*") (Join-Path $dist "export\$slug") }
Remove-Item $shards -Recurse -Force
# Root: send visitors to the default profile.
$def = $manifest.default
Set-Content (Join-Path $dist "index.html") "<!doctype html><meta charset=utf-8><meta name=robots content=noindex><meta http-equiv=refresh content=`"0;url=/$def/`"><a href=`"/$def/`">Chimera</a>"
if (Test-Path web/out) { Remove-Item web/out -Recurse -Force }
Move-Item $dist web/out
if (-not (Test-Path web/out/index.html)) { Write-Error "web/out was not built."; exit 1 }
Copy-Item deploy/cloudflare/_headers web/out/_headers -Force
Step "Check Cloudflare free limits" { & $chimera check-site web/out }
Step "Deploy to Cloudflare" { npx wrangler deploy --config deploy/cloudflare/wrangler.jsonc }
Pop-Location
