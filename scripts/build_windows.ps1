# Gera o executável e o instalador do NKQC Level no Windows.
# Uso:  powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

Write-Host "1/3 - Gerando o executável (PyInstaller)..."
# Os descritores do qc-mcp são dados do pacote: sem eles o exe cai no
# fallback 'extract_protos' e não conecta no Quad Cortex.
# O qc-mcp 0.5.0+ traz nativamente o suporte ao CorOS 4.2 (descritores 4.0/4.1/4.2).
python -c "import sys, pathlib, importlib.metadata as m, qc_mcp; v = m.version('qc-mcp'); p = pathlib.Path(qc_mcp.__file__).parent; ok = tuple(int(x) for x in v.split('.')[:3]) >= (0, 5, 0) and (p / 'descriptors' / 'qc_descriptors-4.2.pb').is_file(); print(v, p); sys.exit(0 if ok else 1)"
if ($LASTEXITCODE -ne 0) {
    throw "Instale o qc-mcp 0.5.0 ou mais novo: python -m pip install --upgrade 'git+https://github.com/lexasoft123/qc-mcp'"
}
$qc = (python -c "import qc_mcp, pathlib; print(pathlib.Path(qc_mcp.__file__).parent)").Trim()
Write-Host "      qc-mcp em $qc"
python -m PyInstaller --noconfirm --clean --windowed --name "NKQC Level" `
    --icon "assets\icon.ico" `
    --add-data "data;data" `
    --add-data "assets;assets" `
    --add-data "$qc\descriptors;qc_mcp\descriptors" `
    --add-data "$qc\ModelRepo.xml;qc_mcp" `
    --add-data "$qc\ModelRepo-4.1.xml;qc_mcp" `
    NKQCLevel.pyw

$iscc = $null
$comando = Get-Command iscc -ErrorAction SilentlyContinue
if ($null -ne $comando) {
    $iscc = $comando.Source
} else {
    $possiveis = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    )
    foreach ($caminho in $possiveis) {
        if (Test-Path $caminho) { $iscc = $caminho; break }
    }
}

if ($null -eq $iscc) {
    Write-Host "2/3 - Inno Setup não encontrado."
    Write-Host "      Instale com: winget install JRSoftware.InnoSetup"
    Write-Host "      O executável já está em 'dist\NKQC Level\NKQC Level.exe'."
    exit 0
}

Write-Host "2/3 - Compilando o instalador (Inno Setup)..."
& $iscc "scripts\nkqc-level.iss"

Write-Host "3/3 - Pronto: dist\NKQC-Level-Setup-*.exe"
