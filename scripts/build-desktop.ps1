$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
& npm.cmd --prefix frontend ci
if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency installation failed.' }
& npm.cmd --prefix frontend run build
if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
& uv sync --frozen --extra desktop --extra build
if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed.' }
& uv run --frozen pyinstaller --noconfirm DarkFactory.spec
if ($LASTEXITCODE -ne 0) { throw 'Desktop build failed.' }
Copy-Item -LiteralPath scripts,images,examples,docs -Destination dist/DarkFactory -Recurse -Force
Copy-Item -LiteralPath README.md -Destination dist/DarkFactory
Write-Output 'Desktop bundle: dist/DarkFactory/DarkFactory.exe'
