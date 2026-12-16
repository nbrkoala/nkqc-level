# Gera o executável e o instalador do NKQC Level no Windows.
# Uso:  powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

Write-Host "1/3 - Gerando o executável (PyInstaller)..."
# Os descritores do qc-mcp são dados do pacote: sem eles o exe cai no
# fallback 'extract_protos' e não conecta no Quad Cortex.
$qc = (python -c "import qc_mcp, pathlib; print(pathlib.Path(qc_mcp.__file__).parent)").Trim()
Write-Host "      qc-mcp em $qc"
python -m PyInstaller --noconfirm --clean --windowed --name "NKQC Level" `
    --add-data "data;data" `
    --add-data "$qc\descriptors;qc_mcp\descriptors" `
    --add-data "$qc\ModelRepo.xml;qc_mcp" `
    NKQCLevel.pyw

$iscc = Get-Command iscc -ErrorAction SilentlyContinue
if ($null -eq $iscc) {
    $possiveis = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    )
    foreach ($caminho in $possiveis) {
        if (Test-Path $caminho) { $iscc = Get-Item $caminho; break }
    }
}

if ($null -eq $iscc) {
    Write-Host "2/3 - Inno Setup não encontrado."
    Write-Host "      Instale com: winget install JRSoftware.InnoSetup"
    Write-Host "      O executável já está em 'dist\NKQC Level\NKQC Level.exe'."
    exit 0
}

Write-Host "2/3 - Compilando o instalador (Inno Setup)..."
& $iscc.Source "scripts\nkqc-level.iss"

Write-Host "3/3 - Pronto: dist\NKQC-Level-Setup-*.exe"
