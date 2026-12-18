# Build the standalone trainer exe (PyInstaller, one file, no console).
# Usage:  powershell -ExecutionPolicy Bypass -File tools\build_exe.ps1
# Requires: python 3.14 x64 + pyinstaller (pip install pyinstaller -i https://pypi.tuna.tsinghua.edu.cn/simple)
$root = Split-Path -Parent $PSScriptRoot
$trainer = Join-Path $root 'trainer'
$out = Join-Path $root 'dist'
$work = Join-Path $root 'build'
python -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name CrashlandsTrainer `
    --icon "$trainer\icon.ico" `
    --add-data "$trainer\item_names.json;." `
    --distpath $out --workpath $work --specpath $work `
    "$trainer\cl_trainer.py"
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed' }
Write-Host "built: $out\CrashlandsTrainer.exe"
