# Deploy Kaagaz to Google Cloud Run (one service, one container).
#
#   .\scripts\deploy_cloud_run.ps1 -Project YOUR_PROJECT_ID            first deploy and every update
#   .\scripts\deploy_cloud_run.ps1 -Project YOUR_PROJECT_ID -DryRun    show what would happen, change nothing
#
# API keys are read from .env and stored in Secret Manager; they are never printed, put on a command line or
# built into the image. The Studio key is created on the first run and kept in -KeyFile, outside the repo.
param(
    [Parameter(Mandatory = $true)][string]$Project,
    [string]$Region = "asia-south1",
    [string]$Service = "kaagaz",
    [string]$KeyFile = "",
    [switch]$DryRun
)
$root = Split-Path $PSScriptRoot -Parent
if (-not $KeyFile) { $KeyFile = Join-Path (Split-Path $root -Parent) "personal\cloud_run_studio_key.txt" }

function Invoke-Gcloud {
    if ($DryRun) { Write-Host "  would run: gcloud $($args -join ' ')" -ForegroundColor DarkGray; return }
    & gcloud @args
    if ($LASTEXITCODE -ne 0) { throw "gcloud $($args[0]) $($args[1]) failed (see the message above)" }
}

Write-Host "1/5 Reading .env"
$envFile = Join-Path $root ".env"
if (-not (Test-Path $envFile)) { throw ".env not found. Copy .env.example to .env and fill in the keys." }
$values = @{}
foreach ($line in [IO.File]::ReadAllLines($envFile)) {
    if ($line -match '^\s*([A-Z_]+)\s*=\s*(.*?)\s*$') { $values[$Matches[1]] = $Matches[2].Trim('"').Trim("'") }
}
$secrets = @{}
foreach ($name in "SARVAM_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY") {
    if ($values[$name]) { $secrets[$name] = $values[$name]; Write-Host "  $name found" } else { Write-Host "  $name is empty, skipped" }
}
if (-not ($secrets["GROQ_API_KEY"] -or $secrets["GEMINI_API_KEY"])) { throw "At least one of GROQ_API_KEY / GEMINI_API_KEY is needed." }
if (Test-Path $KeyFile) { $secrets["KAAGAZ_STUDIO_KEY"] = [IO.File]::ReadAllText($KeyFile).Trim() }
elseif ($DryRun) { $secrets["KAAGAZ_STUDIO_KEY"] = "dry-run" }
else {
    $bytes = New-Object byte[] 18
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create(); $rng.GetBytes($bytes)
    $secrets["KAAGAZ_STUDIO_KEY"] = [Convert]::ToBase64String($bytes).Replace("+", "-").Replace("/", "_")
    New-Item -ItemType Directory -Force -Path (Split-Path $KeyFile -Parent) | Out-Null
    [IO.File]::WriteAllText($KeyFile, $secrets["KAAGAZ_STUDIO_KEY"])
}

Write-Host "2/5 Turning on the Google services (first time: about a minute)"
Invoke-Gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com --project $Project --quiet

Write-Host "3/5 Service account (can read these secrets and nothing else)"
$account = "$Service-run@$Project.iam.gserviceaccount.com"
$known = @(); if (-not $DryRun) { $known = @(gcloud iam service-accounts list --project $Project --format "value(email)") }
if ($known -notcontains $account) {
    Invoke-Gcloud iam service-accounts create "$Service-run" --project $Project --display-name "Kaagaz Cloud Run" --quiet
    if (-not $DryRun) { Start-Sleep -Seconds 10 }  # a new account takes a moment to become visible
}

Write-Host "4/5 Secrets"
$existing = @(); if (-not $DryRun) { $existing = @(gcloud secrets list --project $Project --format "value(name.basename())") }
$mounts = @()
foreach ($name in ($secrets.Keys | Sort-Object)) {
    $id = "$Service-" + $name.ToLower().Replace("_", "-").Replace("kaagaz-", "")
    if ($existing -notcontains $id) { Invoke-Gcloud secrets create $id --project $Project --replication-policy automatic --quiet }
    $current = $null
    if ($existing -contains $id) { $current = (gcloud secrets versions access latest --secret $id --project $Project) -join "" }
    if ($current -ne $secrets[$name]) {
        $tmp = [IO.Path]::GetTempFileName()
        try {
            if (-not $DryRun) { [IO.File]::WriteAllText($tmp, $secrets[$name]) }  # no newline, no BOM
            Invoke-Gcloud secrets versions add $id --project $Project --data-file $tmp --quiet
        } finally { Remove-Item $tmp -Force -Confirm:$false }
    } else { Write-Host "  $id unchanged" }
    Invoke-Gcloud secrets add-iam-policy-binding $id --project $Project --member "serviceAccount:$account" --role roles/secretmanager.secretAccessor --quiet --format none
    $mounts += "${name}=${id}:latest"
}

Write-Host "5/5 Building and deploying (5 to 10 minutes the first time)"
# One instance: sessions and the live view are in memory. 60 min timeout: live voice and Studio events are long requests.
Invoke-Gcloud run deploy $Service --source $root --project $Project --region $Region --service-account $account `
    --allow-unauthenticated --max-instances 1 --min-instances 0 --cpu 1 --memory 1Gi --cpu-boost --concurrency 200 `
    --timeout 3600 --set-env-vars "KAAGAZ_RATE_LIMIT=60,KAAGAZ_DEMO_LOGIN=1" --set-secrets ($mounts -join ",") --quiet

if ($DryRun) { Write-Host "`nDry run: nothing was changed."; return }
$url = gcloud run services describe $Service --project $Project --region $Region --format "value(status.url)"
Write-Host "`nDone."
Write-Host "  Site       $url/"
Write-Host "  Assistant  $url/app/"
Write-Host "  Studio     $url/gov/console/   (key is in $KeyFile)"
try { $h = Invoke-RestMethod "$url/health" -TimeoutSec 90; Write-Host "  Health     ok=$($h.ok) voice=$($h.voice.sarvam_key)" }
catch { Write-Host "  Health     not answering yet: $($_.Exception.Message)" }
