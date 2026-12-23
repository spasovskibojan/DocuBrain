# Deploys the public demo: the API to Render (default), a Hugging Face Space or Modal, the frontend to GitHub Pages.
# Needs Docker Desktop (for seeding), the GitHub CLI (logged in), Node, and either `hf auth login` (write token)
# or the Modal CLI (when using -Platform modal). App settings are read from deploy/backend.env.
#
#   .\deploy\deploy.ps1 -ApiUrl https://<service>.onrender.com   # everything
#   .\deploy\deploy.ps1 -Platform modal
#   .\deploy\deploy.ps1 -Only backend
#   .\deploy\deploy.ps1 -Only seed -SamplesDir C:\path\to\samples
#   .\deploy\deploy.ps1 -Only seed -RefreshAnswers         # after changing the prompt or retrieval

param(
    [ValidateSet("all", "backend", "seed", "frontend")][string]$Only = "all",
    [ValidateSet("render", "huggingface", "modal")][string]$Platform = "render",
    [string]$ApiUrl = "",
    [string]$SamplesDir = "",
    [switch]$RefreshAnswers,
    [string]$Modal = "$env:LOCALAPPDATA\docubrain-deploy-venv\Scripts\modal.exe"
)

$SecretName = "docubrain"
$AppName = "docubrain"
$SeedImage = "docubrain-backend:demo"
$PagesBranch = "gh-pages"
$SpaceName = "docubrain"
# Keep in step with the routes in frontend/src/App.jsx
$AppRoutes = "login", "dashboard", "upload", "chat", "workflows", "workflows/extractor", "workflows/brief", "workflows/diff"

$Root = Split-Path $PSScriptRoot -Parent
$EnvFile = Join-Path $PSScriptRoot "backend.env"
if (-not $SamplesDir) { $SamplesDir = Join-Path $Root "samples" }
$ModalPython = Join-Path (Split-Path $Modal) "python.exe"
if (-not (Test-Path $Modal)) { $Modal = "modal"; $ModalPython = "python" }
$SpaceScript = Join-Path $PSScriptRoot "huggingface\deploy_space.py"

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
    if ($ApiUrl) { return $ApiUrl.TrimEnd('/') }
    if ($Platform -eq "render") {
        Write-Host "FAILED: pass -ApiUrl https://<your-service>.onrender.com when using -Platform render" -ForegroundColor Red
        exit 1
    }
    if ($Platform -eq "huggingface") {
        $url = & $ModalPython $SpaceScript url --space $SpaceName
        Assert-Ok "read Space URL"
        return $url.Trim()
    }
    $url = & $ModalPython -c "import modal; print(modal.Function.from_name('$AppName', 'api').get_web_url())"
    Assert-Ok "read API URL"
    return $url.Trim()
}

function Get-PagesOrigin($repo) {
    return "https://$($repo.Owner.ToLower()).github.io"
}

function Deploy-Space($repo) {
    & $ModalPython -m pip install -q huggingface_hub
    Assert-Ok "install huggingface_hub"

    Write-Host "Deploying the API to the Hugging Face Space (the first build takes about 10 minutes)..." -ForegroundColor Cyan
    & $ModalPython $SpaceScript deploy --space $SpaceName --env-file $EnvFile --cors-origin (Get-PagesOrigin $repo)
    Assert-Ok "Space deploy"
}

function Deploy-Backend($repo) {
    Write-Host "Updating the Modal secret..." -ForegroundColor Cyan
    $dotenv = Join-Path ([System.IO.Path]::GetTempPath()) "docubrain-$([guid]::NewGuid()).env"
    $lines = @(Get-Content $EnvFile) + "CORS_ORIGINS=[`"$(Get-PagesOrigin $repo)`"]"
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
    $seedOptions = @()
    if ($RefreshAnswers) { $seedOptions += "--refresh-answers" }
    docker run --rm --env-file $EnvFile -v "${SamplesDir}:/samples:ro" $SeedImage python -m scripts.seed_demo /samples @seedOptions
    Assert-Ok "seed demo"
}

function Publish-Pages($repo, $distDir) {
    $publishDir = Join-Path ([System.IO.Path]::GetTempPath()) "docubrain-pages-$([guid]::NewGuid())"
    Copy-Item $distDir $publishDir -Recurse
    # GitHub Pages answers unknown paths with 404.html, so deep links still load the app
    $index = Join-Path $publishDir "index.html"
    Copy-Item $index (Join-Path $publishDir "404.html")
    # A page for each known route, so refreshing it does not return status 404
    foreach ($route in $AppRoutes) {
        New-Item (Join-Path $publishDir $route) -ItemType Directory -Force | Out-Null
        Copy-Item $index (Join-Path $publishDir "$route/index.html")
    }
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
if ($Only -in @("all", "backend")) {
    switch ($Platform) {
        "render" { Write-Host "Render builds the pushed deploy-render branch itself (see render.yaml)." -ForegroundColor Cyan }
        "huggingface" { Deploy-Space $repo }
        "modal" { Deploy-Backend $repo }
    }
}
if ($Only -in @("all", "seed")) { Seed-Demo }
if ($Only -in @("all", "frontend")) { Deploy-Frontend $repo }

Write-Host "Frontend: https://$($repo.Owner.ToLower()).github.io/$($repo.Name)/" -ForegroundColor Green
# Seeding does not need the address of the API, so it may be missing here
if ($ApiUrl -or $Platform -ne "render") { Write-Host "API:      $(Get-ApiUrl)" -ForegroundColor Green }
