$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$BridgeExe = Join-Path $RepoRoot "CardioBan_connector_cpp\stream_bridge\out\x64\Release\CardioBanStreamBridge.exe"

if (-not (Test-Path $PythonExe)) {
    throw "Virtual environment Python not found at $PythonExe"
}
if (-not (Test-Path $BridgeExe)) {
    throw "C++ bridge executable not found at $BridgeExe. Build CardioBanStreamBridge.vcxproj (Release|x64) first."
}

$BuildDir = Join-Path $RepoRoot "build"
New-Item -ItemType Directory -Force -Path $BuildDir | Out-Null
$env:PYINSTALLER_CONFIG_DIR = Join-Path $BuildDir "pyinstaller-cache"

# Create a 256x256 PNG-backed .ico from assets\iism_logo.png using Windows .NET System.Drawing
$LogoPng = Join-Path $RepoRoot "assets\iism_logo.png"
$IconPath = Join-Path $BuildDir "iism_logo.ico"
$ResizedPng = Join-Path $BuildDir "iism_logo_256.png"

Add-Type -AssemblyName System.Drawing
$src = [System.Drawing.Image]::FromFile($LogoPng)
$bmp = New-Object System.Drawing.Bitmap 256, 256
$gfx = [System.Drawing.Graphics]::FromImage($bmp)
$gfx.Clear([System.Drawing.Color]::Transparent)
$gfx.InterpolationMode = [System.Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
$scale = [Math]::Min(256.0 / $src.Width, 256.0 / $src.Height)
$drawW = [int][Math]::Round($src.Width * $scale)
$drawH = [int][Math]::Round($src.Height * $scale)
$drawX = [int]((256 - $drawW) / 2)
$drawY = [int]((256 - $drawH) / 2)
$gfx.DrawImage($src, $drawX, $drawY, $drawW, $drawH)
$bmp.Save($ResizedPng, [System.Drawing.Imaging.ImageFormat]::Png)
$gfx.Dispose()
$bmp.Dispose()
$src.Dispose()

$pngBytes = [System.IO.File]::ReadAllBytes($ResizedPng)
$ms = New-Object System.IO.MemoryStream
$bw = New-Object System.IO.BinaryWriter $ms
# ICONDIR: reserved(2)=0, type(2)=1 (ICO), count(2)=1
$bw.Write([uint16]0)
$bw.Write([uint16]1)
$bw.Write([uint16]1)
# ICONDIRENTRY: width=0(256), height=0(256), colors=0, reserved=0, planes=1, bpp=32, size, offset=22
$bw.Write([byte]0)
$bw.Write([byte]0)
$bw.Write([byte]0)
$bw.Write([byte]0)
$bw.Write([uint16]1)
$bw.Write([uint16]32)
$bw.Write([uint32]$pngBytes.Length)
$bw.Write([uint32]22)
$bw.Write($pngBytes)
$bw.Flush()
[System.IO.File]::WriteAllBytes($IconPath, $ms.ToArray())
$bw.Dispose()
$ms.Dispose()

& $PythonExe -m PyInstaller --noconfirm --clean (Join-Path $RepoRoot "CardioBAN.spec")
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed with exit code $LASTEXITCODE"
}

$BuiltExe = Join-Path $RepoRoot "dist\CardioBAN.exe"
$TargetExe = Join-Path $RepoRoot "CardioBAN.exe"
Copy-Item -Path $BuiltExe -Destination $TargetExe -Force
Write-Host "Portable executable created at: $TargetExe"
