[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$CommentaryArgs
)

$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Local virtual environment not found: $Python. Run the project setup first."
}

$ToolsDirectory = Join-Path $ProjectRoot 'tools'
$ffmpeg = Get-ChildItem -Path (Join-Path $ToolsDirectory 'ffmpeg') -Recurse -Filter 'ffmpeg.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $ffmpeg) {
    $fallbackFfmpegPath = & $Python -c "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())" 2>$null
    if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $fallbackFfmpegPath)) {
        $ffmpeg = Get-Item -LiteralPath $fallbackFfmpegPath
    }
}
if ($ffmpeg) {
    $env:Path = "$(Split-Path -Parent $ffmpeg.FullName);$env:Path"
    if (Test-Path -LiteralPath (Join-Path $ToolsDirectory 'ffprobe.cmd')) {
        $env:Path = "$ToolsDirectory;$env:Path"
    }
}
else {
    Write-Warning 'Project-local FFmpeg is not installed yet. Text-only runs with --no-tts still work.'
}

$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

& $Python (Join-Path $ProjectRoot 'run_simple_commentary.py') @CommentaryArgs
exit $LASTEXITCODE
