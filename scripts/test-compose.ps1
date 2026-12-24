# Run from an existing local Compose stack. Only the verification process mounts the reference set.
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    docker compose exec -T worker python -c "import os,sys; sys.exit(any(os.getenv(k,'offline') != 'offline' for k in ('SNAPTRIAGE_VISION','SNAPTRIAGE_TRIAGE')))"
    if ($LASTEXITCODE) { throw 'Start the Compose worker in offline mode for this check.' }
    docker compose run --rm --no-deps -T `
        -v "${PWD}/tests:/app/tests:ro" -v "${PWD}/fixtures:/app/fixtures:ro" `
        -v "${PWD}/evaluation:/app/evaluation:ro" `
        -v "${PWD}/scripts/assess.py:/app/scripts/assess.py:ro" `
        init python -m unittest discover -s tests -v
    if ($LASTEXITCODE) { throw 'Integration tests failed.' }
    docker compose run --rm --no-deps -T -v "${PWD}/fixtures:/check/fixtures:ro" `
        -v "${PWD}/scripts/compose_smoke.py:/check/smoke.py:ro" init python /check/smoke.py
    if ($LASTEXITCODE) { throw 'HTTP and OCR check failed.' }
    docker compose run --rm --no-deps -T -v "${PWD}/fixtures:/app/fixtures:ro" `
        -v "${PWD}/evaluation:/app/evaluation:ro" -v "${PWD}/scripts/evaluate_reference.py:/app/scripts/evaluate_reference.py:ro" `
        init python /app/scripts/evaluate_reference.py
    if ($LASTEXITCODE) { throw 'Reference evaluation failed.' }
    docker compose run --rm --no-deps -T -v "${PWD}/fixtures:/app/fixtures:ro" `
        -v "${PWD}/evaluation:/app/evaluation:ro" -v "${PWD}/scripts:/app/scripts:ro" `
        init python /app/scripts/assess.py acceptance offline
    if ($LASTEXITCODE) { throw 'Release acceptance failed.' }
}
finally { Pop-Location }
