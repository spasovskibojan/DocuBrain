# Deploys the public demo: the API to Google Cloud Run, the frontend to Cloudflare Pages.
# Needs Docker Desktop, gcloud (logged in) and Node. Settings are read from deploy/backend.env.
#
#   .\deploy\deploy.ps1 -Project my-gcp-project              # everything
#   .\deploy\deploy.ps1 -Project my-gcp-project -Only backend
#   .\deploy\deploy.ps1 -Project my-gcp-project -Only seed -SamplesDir C:\path\to\samples

param(
    [Parameter(Mandatory = $true)][string]$Project,
    [ValidateSet("all", "backend", "seed", "frontend")][string]$Only = "all",
    [string]$Region = "europe-west1",
    [string]$PagesProject = "docubrain",
    [string]$SamplesDir = ""
)

$Service = "docubrain-api"
$Repository = "docubrain"
$Image = "$Region-docker.pkg.dev/$Project/$Repository/backend:latest"
$Root = Split-Path $PSScriptRoot -Parent
$EnvFile = Join-Path $PSScriptRoot "backend.env"
if (-not $SamplesDir) { $SamplesDir = Join-Path $Root "samples" }

function Assert-Ok($step) {
    if ($LASTEXITCODE -ne 0) { Write-Host "FAILED: $step" -ForegroundColor Red; exit 1 }
}

function Read-EnvFile {
    $values = [ordered]@{}
    foreach ($line in Get-Content $EnvFile) {
        if ($line -match '^\s*([A-Z_][A-Z0-9_]*)=(.*)$') { $values[$Matches[1]] = $Matches[2] }
    }
    return $values
}

# gcloud takes env vars as YAML; single quotes keep JSON values such as CORS_ORIGINS literal
function Write-EnvYaml($path) {
    $lines = (Read-EnvFile).GetEnumerator() | ForEach-Object { "$($_.Key): '$($_.Value -replace "'", "''")'" }
    Set-Content -Path $path -Value $lines -Encoding utf8
}

function Get-ServiceUrl {
    $url = gcloud run services describe $Service --project $Project --region $Region --format "value(status.url)"
    Assert-Ok "read service URL"
    return $url
}

function Deploy-Backend {
    Write-Host "Building and pushing the API image..." -ForegroundColor Cyan
    gcloud services enable run.googleapis.com artifactregistry.googleapis.com --project $Project
    Assert-Ok "enable APIs"
    gcloud artifacts repositories describe $Repository --project $Project --location $Region *> $null
    if ($LASTEXITCODE -ne 0) {
        gcloud artifacts repositories create $Repository --project $Project --location $Region --repository-format docker
        Assert-Ok "create image repository"
    }
    gcloud auth configure-docker "$Region-docker.pkg.dev" --quiet
    Assert-Ok "docker auth"
    docker build -t $Image (Join-Path $Root "backend")
    Assert-Ok "image build"
    docker push $Image
    Assert-Ok "image push"

    Write-Host "Deploying to Cloud Run..." -ForegroundColor Cyan
    $envYaml = Join-Path ([System.IO.Path]::GetTempPath()) "docubrain-cloudrun-env.yaml"
    Write-EnvYaml $envYaml
    try {
        # One instance at most bounds the cost; zero when idle keeps it in the free tier
        gcloud run deploy $Service --project $Project --region $Region --image $Image `
            --port 8000 --memory 2Gi --cpu 1 --min-instances 0 --max-instances 1 --concurrency 20 `
            --cpu-boost --timeout 300 --allow-unauthenticated --env-vars-file $envYaml
        Assert-Ok "Cloud Run deploy"
    }
    finally {
        Remove-Item $envYaml
    }
}

# Qdrant Cloud suspends a free cluster after a week without requests; the health checks touch every store
function Ensure-KeepAlive {
    gcloud services enable cloudscheduler.googleapis.com --project $Project
    Assert-Ok "enable Cloud Scheduler"
    $serviceUrl = Get-ServiceUrl
    $jobs = @{ "docubrain-keepalive-ready" = "/api/health/ready"; "docubrain-keepalive-redis" = "/api/health" }
    foreach ($job in $jobs.GetEnumerator()) {
        gcloud scheduler jobs describe $job.Key --project $Project --location $Region *> $null
        if ($LASTEXITCODE -eq 0) { continue }
        gcloud scheduler jobs create http $job.Key --project $Project --location $Region `
            --schedule "0 6 */3 * *" --uri "$serviceUrl$($job.Value)" --http-method GET
        Assert-Ok "create $($job.Key)"
    }
}

function Seed-Demo {
    Write-Host "Loading the sample documents into the demo template..." -ForegroundColor Cyan
    docker run --rm --env-file $EnvFile -v "${SamplesDir}:/samples:ro" $Image python -m scripts.seed_demo /samples
    Assert-Ok "seed demo"
}

function Deploy-Frontend {
    Write-Host "Building and deploying the frontend..." -ForegroundColor Cyan
    $apiUrl = "$(Get-ServiceUrl)/api"
    Push-Location (Join-Path $Root "frontend")
    try {
        npm ci
        Assert-Ok "npm ci"
        $env:VITE_API_URL = $apiUrl
        $env:VITE_DEMO_MODE = "true"
        npm run build
        Assert-Ok "frontend build"
        # Fails harmlessly when the project already exists
        npx wrangler pages project create $PagesProject --production-branch main 2>$null
        npx wrangler pages deploy dist --project-name $PagesProject --branch main --commit-dirty=true
        Assert-Ok "Pages deploy"
    }
    finally {
        Remove-Item Env:VITE_API_URL, Env:VITE_DEMO_MODE -ErrorAction SilentlyContinue
        Pop-Location
    }
}

if (-not (Test-Path $EnvFile)) {
    Write-Host "Missing $EnvFile. Copy backend.env.example and fill it in." -ForegroundColor Red
    exit 1
}

if ($Only -in @("all", "backend")) { Deploy-Backend; Ensure-KeepAlive }
if ($Only -in @("all", "seed")) { Seed-Demo }
if ($Only -in @("all", "frontend")) { Deploy-Frontend }

Write-Host "API: $(Get-ServiceUrl)" -ForegroundColor Green
