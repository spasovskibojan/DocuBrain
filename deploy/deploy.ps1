# Deploys the public demo: the API to Modal, the frontend to GitHub Pages.
# Needs Docker Desktop (for seeding), the Modal CLI (logged in), the GitHub CLI (logged in) and Node.
# App settings are read from deploy/backend.env.
#
#   .\deploy\deploy.ps1                                   # everything
#   .\deploy\deploy.ps1 -Only backend
#   .\deploy\deploy.ps1 -Only seed -SamplesDir C:\path\to\samples

param(
    [ValidateSet("all", "backend", "seed", "frontend")][string]$Only = "all",
    [string]$SamplesDir = "",
    [string]$Modal = "$env:LOCALAPPDATA\docubrain-deploy-venv\Scripts\modal.exe"
)

$SecretName = "docubrain"
$AppName = "docubrain"
$SeedImage = "docubrain-backend:demo"
$PagesBranch = "gh-pages"

$Root = Split-Path $PSScriptRoot -Parent
$EnvFile = Join-Path $PSScriptRoot "backend.env"
if (-not $SamplesDir) { $SamplesDir = Join-Path $Root "samples" }
$ModalPython = Join-Path (Split-Path $Modal) "python.exe"
if (-not (Test-Path $Modal)) { $Modal = "modal"; $ModalPython = "python" }

function Assert-Ok($step) {
    if ($LASTEXITCODE -ne 0) { Write-Host "FAILED: $step" -ForegroundColor Red; exit 1 }
}

function Get-GitHubRepo {
    $remote = git -C $Root remote get-url origin
    Assert-Ok "read origin remote"
    if ($remote -notmatch 'github\.com[:/]([^/]+)/([^/.]+)') {
        Write-Host "FAILED: origin is not a GitHub repository" -ForegroundColor Red; exit 1
    }
    return @{ Owner = $Matches[1]; Name = $Matches[2]; Url = $remote }
}

function Get-ApiUrl {
    $url = & $ModalPython -c "import modal; print(modal.Function.from_name('$AppName', 'api').get_web_url())"
    Assert-Ok "read API URL"
    return $url.Trim()
}

function Deploy-Backend($repo) {
    Write-Host "Updating the Modal secret..." -ForegroundColor Cyan
    $dotenv = Join-Path ([System.IO.Path]::GetTempPath()) "docubrain-$([guid]::NewGuid()).env"
    $lines = @(Get-Content $EnvFile) + "CORS_ORIGINS=[`"https://$($repo.Owner.ToLower()).github.io`"]"
    # Windows PowerShell adds a byte order mark to UTF-8 files, which breaks the first key
    [System.IO.File]::WriteAllLines($dotenv, [string[]]$lines, (New-Object System.Text.UTF8Encoding $false))
    try {
        & $Modal secret create $SecretName --from-dotenv $dotenv --force
        Assert-Ok "Modal secret"
    }
    finally {
        Remove-Item $dotenv
    }

    Write-Host "Building and deploying the API on Modal..." -ForegroundColor Cyan
    & $Modal deploy (Join-Path $PSScriptRoot "modal_app.py")
    Assert-Ok "Modal deploy"
}

function Seed-Demo {
    Write-Host "Loading the sample documents into the demo template..." -ForegroundColor Cyan
    docker build -t $SeedImage (Join-Path $Root "backend")
    Assert-Ok "seed image build"
    docker run --rm --env-file $EnvFile -v "${SamplesDir}:/samples:ro" $SeedImage python -m scripts.seed_demo /samples
    Assert-Ok "seed demo"
}

function Publish-Pages($repo, $distDir) {
    $publishDir = Join-Path ([System.IO.Path]::GetTempPath()) "docubrain-pages-$([guid]::NewGuid())"
    Copy-Item $distDir $publishDir -Recurse
    # GitHub Pages answers unknown paths with 404.html, so deep links still load the app
    Copy-Item (Join-Path $publishDir "index.html") (Join-Path $publishDir "404.html")
    New-Item (Join-Path $publishDir ".nojekyll") -ItemType File | Out-Null
    try {
        git -C $publishDir init -q -b $PagesBranch
        git -C $publishDir add -A
        git -C $publishDir commit -q -m "Deploy demo frontend"
        Assert-Ok "pages commit"
        git -C $publishDir push -q --force $repo.Url "${PagesBranch}:${PagesBranch}"
        Assert-Ok "pages push"
    }
    finally {
        Remove-Item $publishDir -Recurse -Force
    }

    gh api "repos/$($repo.Owner)/$($repo.Name)/pages" --silent 2>$null
    if ($LASTEXITCODE -ne 0) {
        gh api -X POST "repos/$($repo.Owner)/$($repo.Name)/pages" -f "source[branch]=$PagesBranch" -f "source[path]=/" --silent
        Assert-Ok "enable GitHub Pages"
    }
}

function Deploy-Frontend($repo) {
    Write-Host "Building and publishing the frontend..." -ForegroundColor Cyan
    Push-Location (Join-Path $Root "frontend")
    try {
        npm ci
        Assert-Ok "npm ci"
        $env:VITE_API_URL = "$(Get-ApiUrl)/api"
        $env:VITE_DEMO_MODE = "true"
        $env:VITE_BASE_PATH = "/$($repo.Name)/"
        npm run build
        Assert-Ok "frontend build"
    }
    finally {
        Remove-Item Env:VITE_API_URL, Env:VITE_DEMO_MODE, Env:VITE_BASE_PATH -ErrorAction SilentlyContinue
        Pop-Location
    }
    Publish-Pages $repo (Join-Path $Root "frontend\dist")
}

if (-not (Test-Path $EnvFile)) {
    Write-Host "Missing $EnvFile. Copy backend.env.example and fill it in." -ForegroundColor Red
    exit 1
}

$repo = Get-GitHubRepo
if ($Only -in @("all", "backend")) { Deploy-Backend $repo }
if ($Only -in @("all", "seed")) { Seed-Demo }
if ($Only -in @("all", "frontend")) { Deploy-Frontend $repo }

Write-Host "Frontend: https://$($repo.Owner.ToLower()).github.io/$($repo.Name)/" -ForegroundColor Green
Write-Host "API:      $(Get-ApiUrl)" -ForegroundColor Green
