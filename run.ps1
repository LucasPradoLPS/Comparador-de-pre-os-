# Sobe o comparador em http://127.0.0.1:8000
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) {
    python -m venv .venv
    .\.venv\Scripts\python -m pip install -r requirements.txt
}
if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    Write-Host "Criei o arquivo .env. Coloque sua SERPAPI_KEY nele para ativar o Google Shopping."
}
# 127.0.0.1: o site fica acessível só neste computador.
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-server-header
