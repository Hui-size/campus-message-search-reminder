[CmdletBinding()]
param(
    [ValidateSet('start','stop','status','backup','restore','init')]
    [string]$Action = 'start',
    [ValidatePattern('^[a-z0-9][a-z0-9_-]*$')]
    [string]$ProjectName = 'msks-mysql',
    [string]$EnvFile = '.env.mysql',
    [ValidateRange(1,65535)][int]$Port = 8080,
    [string]$BackupDir,
    [switch]$NoBuild,
    [switch]$OpenBrowser
)
$ErrorActionPreference = 'Stop'

function New-CampusSecret {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
}
function Invoke-CampusCompose {
    & docker @composeArgs @args
    if ($LASTEXITCODE -ne 0) { throw "Docker Compose failed. Check Docker Desktop and the service logs." }
}
function Test-CampusWeb {
    $health = Invoke-RestMethod -Uri "$url/healthz" -TimeoutSec 10
    if ($health.status -ne 'ok' -or $health.database -ne 'mysql' -or $health.rag -ne $mode) {
        throw 'Unexpected deployment mode or unhealthy backend.'
    }
    Write-Host "Ready at $url/ (MySQL, RAG=$mode)"
}
function Start-CampusWeb {
    $buildFlag = if ($NoBuild) { '--no-build' } else { '--build' }
    Invoke-CampusCompose up -d $buildFlag --wait --wait-timeout 300
    Test-CampusWeb
    if ($OpenBrowser) { Start-Process "$url/" }
}

Push-Location $PSScriptRoot
try {
    $EnvFile = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($EnvFile)
    $composeArgs = @('compose','-p',$ProjectName,'--env-file',$EnvFile,'-f','compose.mysql.yaml')
    $volumes = & docker volume ls -q
    if ($LASTEXITCODE -ne 0) { throw 'Start Docker Desktop with Linux containers first.' }
    $hasData = ($volumes -contains "${ProjectName}_mysql-data") -or ($volumes -contains "${ProjectName}_attachment-data")
    if ($Action -eq 'restore' -and $hasData) { throw 'Restore requires a new project with no existing volumes.' }
    if (!(Test-Path -LiteralPath $EnvFile -PathType Leaf)) {
        if ($hasData -or $Action -notin @('init','start','restore')) {
            throw 'Configuration missing. Recover the original private env file before continuing.'
        }
        $template = Get-Content -LiteralPath '.env.mysql.example' -Raw -Encoding UTF8
        foreach ($key in @('MYSQL_PASSWORD','MYSQL_ROOT_PASSWORD','SESSION_SECRET')) {
            $template = $template -replace "(?m)^$key=.*$", "$key=$(New-CampusSecret)"
        }
        $template = $template -replace '(?m)^WEB_PORT=.*$', "WEB_PORT=$Port"
        $stream = [IO.File]::Open($EnvFile,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write)
        try {
            $bytes = [Text.Encoding]::UTF8.GetBytes($template)
            $stream.Write($bytes,0,$bytes.Length)
        } finally { $stream.Dispose() }
        Write-Host "Created private configuration: $EnvFile"
    }
    if ($Action -eq 'stop') { Invoke-CampusCompose stop; return }
    $settings = (Invoke-CampusCompose config --format json | Out-String | ConvertFrom-Json).services
    $mysql = $settings.mysql.environment
    $api = $settings.backend.environment
    foreach ($value in @($mysql.MYSQL_PASSWORD,$mysql.MYSQL_ROOT_PASSWORD,$api.SESSION_SECRET)) {
        if (!$value -or $value.StartsWith('replace-')) { throw 'Replace all placeholder secrets in your private env file.' }
    }
    if ($api.SESSION_SECRET.Length -lt 32 -or $mysql.MYSQL_PASSWORD -notmatch '^[A-Za-z0-9._~-]+$') {
        throw 'Use a URL-safe MySQL password and a session secret of at least 32 characters.'
    }
    $mode = $api.RAG_MODE
    if ($mode -eq 'real' -and ($settings.backend.build.args.INSTALL_RAG -ne '1' -or
        !$api.PARATERA_API_KEY -or !$api.PARATERA_BASE_URL -or !$api.DEEPSEEK_MODEL -or !$api.EMBEDDING_MODEL)) {
        throw 'Real mode requires INSTALL_RAG=1 and private provider settings.'
    }
    $webPort = $settings.frontend.ports[0].published
    if ($PSBoundParameters.ContainsKey('Port') -and $webPort -ne $Port) {
        throw 'Port differs from existing configuration. Set WEB_PORT in the private env file.'
    }
    $url = "http://127.0.0.1:$webPort"
    switch ($Action) {
        'init' { Write-Host "Configuration valid for $ProjectName at $url"; return }
        'start' { Start-CampusWeb }
        'status' { Invoke-CampusCompose ps -a; Test-CampusWeb }
        'backup' {
            if (!$hasData) { throw 'No deployment volumes for this project.' }
            Test-CampusWeb
            if (!$BackupDir) { $BackupDir = "backups/$ProjectName-$(Get-Date -Format yyyyMMdd-HHmmss)" }
            if (Test-Path -LiteralPath $BackupDir) { throw 'Choose a new backup directory.' }
            $folder = (New-Item -ItemType Directory -Path $BackupDir).FullName
            if ($mode -eq 'real') { Write-Warning 'Milvus needs a separate, coordinated snapshot. See deployment guide.' }
            Invoke-CampusCompose stop frontend backend
            try {
                Invoke-CampusCompose run --rm -T --no-deps -v "${folder}:/backup" maintenance backup
            } finally {
                Invoke-CampusCompose up -d --no-build --wait --wait-timeout 300
            }
            Test-CampusWeb
            Write-Host "Saved MySQL and attachments in $folder"
        }
        'restore' {
            if (!$BackupDir) { throw 'Supply -BackupDir with a trusted backup.' }
            $folder = (Resolve-Path -LiteralPath $BackupDir).Path
            foreach ($file in @('SHA256SUMS','data.sql','attachments.tar.gz')) {
                if (!(Test-Path -LiteralPath (Join-Path $folder $file) -PathType Leaf)) { throw "Missing $file" }
            }
            Invoke-CampusCompose up -d --wait --wait-timeout 180 mysql
            Invoke-CampusCompose run --rm -T --no-deps -v "${folder}:/backup:ro" maintenance restore
            Start-CampusWeb
        }
    }
} finally { Pop-Location }
