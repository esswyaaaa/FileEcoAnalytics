# FileEco Analytics
# Scheduled automatic archiving

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot

$PythonPath = Join-Path `
    $ProjectRoot ".venv\Scripts\python.exe"

$ExitCode = 1

try {

    if (-not (Test-Path -LiteralPath $PythonPath)) {

        throw "Python virtual environment not found."
    }

    Push-Location -LiteralPath $ProjectRoot

    try {

        $env:PYTHONUTF8 = "1"

        & $PythonPath -m flask automatic-archive `
            --username admin `
            --batch-limit 100 `
            --execute `
            --scheduled

        $ExitCode = $LASTEXITCODE

    }
    finally {

        Pop-Location
    }

}
catch {

    Write-Error -Message $_.Exception.Message `
        -ErrorAction Continue

    $ExitCode = 1
}

exit $ExitCode