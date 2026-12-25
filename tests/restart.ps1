$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $port = docker compose -p lifemap-ai -f compose.yaml port db 5432
    $expected = docker compose -p lifemap-ai -f compose.yaml config --format json |
        ConvertFrom-Json
    $published = $expected.services.db.ports[0].published
    if (!$published -or $port -ne "127.0.0.1:$published") {
        throw 'Unexpected LifeMap DB binding'
    }
    $restarted = $false
    docker compose -p lifemap-ai -f compose.yaml exec -T python python -u -m pytest -q -s -m restart tests/test_db.py |
        ForEach-Object {
            Write-Output $_
            if ($_ -eq 'LIFEMAP_READY_FOR_RESTART' -and !$restarted) {
                docker compose -p lifemap-ai -f compose.yaml restart db
                if ($LASTEXITCODE -ne 0) { throw 'DB restart failed' }
                $restarted = $true
            }
        }
    if (!$restarted -or $LASTEXITCODE -ne 0) { throw 'Persistence test failed' }
} finally {
    Pop-Location
}
