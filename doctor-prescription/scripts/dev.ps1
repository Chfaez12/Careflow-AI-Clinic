$ErrorActionPreference = 'Stop'

$projectRoot = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $projectRoot '.env.local'
if (-not (Test-Path -LiteralPath $envFile)) {
    throw 'Copy .env.example to .env.local and configure the scribe LiveKit credentials first.'
}

Get-Content -LiteralPath $envFile | ForEach-Object {
    if ($_ -match '^\s*(SCRIBE_LIVEKIT_URL|SCRIBE_LIVEKIT_API_KEY|SCRIBE_LIVEKIT_API_SECRET)\s*=\s*(.*)\s*$') {
        $sourceName = $matches[1]
        $value = $matches[2].Trim().Trim('"').Trim("'")
        $targetName = $sourceName -replace '^SCRIBE_', ''
        [Environment]::SetEnvironmentVariable($targetName, $value, 'Process')
    }
}

if (-not $env:LIVEKIT_URL -or -not $env:LIVEKIT_API_KEY -or -not $env:LIVEKIT_API_SECRET) {
    throw 'SCRIBE_LIVEKIT_URL, SCRIBE_LIVEKIT_API_KEY, and SCRIBE_LIVEKIT_API_SECRET are required.'
}

Push-Location $projectRoot
try {
    uv run src/agent.py dev
} finally {
    Pop-Location
}
