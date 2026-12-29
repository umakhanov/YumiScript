#!/usr/bin/env python3
"""Regenerate platform/verify_pe_on_windows.ps1: the one-command check for a Windows owner.  The four demo executables are embedded (base64) so that the script needs
nothing but Windows PowerShell; tests/platform/test_pe.py fails when the embedded files differ from what selfhost/native/targets/pe/pe_main.yus writes today.
    python3 platform/make_verify_pe.py          (uses the Python reference to run pe_main.yus)"""
import base64
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = r'''# Run this ON WINDOWS (10 or 11, x64; ARM64 Windows runs x64 programs under emulation), in Windows PowerShell 5.1 or PowerShell 7, from anywhere:
#     powershell -ExecutionPolicy Bypass -File platform\verify_pe_on_windows.ps1
# It needs NOTHING but PowerShell: the four demo executables written by selfhost/native/targets/pe/pe_main.yus (exit42, hello) and winrt_main.yus (heapdemo, catdemo: the runtime layer winlayer.yus) are embedded below (base64; SHA-256 checked), written to a temporary
# directory, run, and judged.  Nothing outside that directory is changed.  Antivirus or SmartScreen may block an unsigned program: that is then a FAIL of the run, not of the format -
# say so in the report.
# Expected last line on success:   RESULT: PASS (11 of 11 checks)   - and then, and only then, "the PE writer's four demo files run on this Windows version" is true;
# nothing else about Windows support follows from it (docs/PLATFORMS.md, section 6.2).
# On failure send the whole output.
# Regenerate this file with `python3 platform/make_verify_pe.py` (tests/platform/test_pe.py checks that the embedded files are current).
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') {
    Write-Output "RESULT: NOT RUN (this is not Windows: OS=$env:OS)"
    exit 2
}
$pass = 0
$total = 0
function Check($name, $ok, $detail) {
    $script:total++
    if ($ok) { $script:pass++; Write-Output "PASS  $name" } else { Write-Output "FAIL  $name  $detail" }
}
$dir = Join-Path ([IO.Path]::GetTempPath()) ("yumiscript-pe-" + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $dir | Out-Null
$files = @{
    'exit42.exe' = @{ Sha = '@@SHA_EXIT42@@'; Data = '@@B64_EXIT42@@' }
    'hello.exe'  = @{ Sha = '@@SHA_HELLO@@'; Data = '@@B64_HELLO@@' }
    'heapdemo.exe' = @{ Sha = '@@SHA_HEAPDEMO@@'; Data = '@@B64_HEAPDEMO@@' }
    'catdemo.exe'  = @{ Sha = '@@SHA_CATDEMO@@'; Data = '@@B64_CATDEMO@@' }
}
foreach ($name in $files.Keys) {
    $path = Join-Path $dir $name
    [IO.File]::WriteAllBytes($path, [Convert]::FromBase64String($files[$name].Data))
    $sha = (Get-FileHash -Algorithm SHA256 -Path $path).Hash.ToLower()
    Check "$name has the expected SHA-256" ($sha -eq $files[$name].Sha) "got $sha"
}
$exit = Join-Path $dir 'exit42.exe'
$hello = Join-Path $dir 'hello.exe'
try {
    & $exit
    Check "exit42.exe exits with status 42 (ExitProcess)" ($LASTEXITCODE -eq 42) "status $LASTEXITCODE"
} catch {
    Check "exit42.exe exits with status 42 (ExitProcess)" $false $_.Exception.Message
}
try {
    $text = (& $hello | Out-String)
    $status = $LASTEXITCODE
    Check "hello.exe prints its message (GetStdHandle + WriteFile)" ($text.Trim() -eq 'Hello from YumiScript on Windows x86-64') "output: $text"
    Check "hello.exe exits with status 0" ($status -eq 0) "status $status"
} catch {
    Check "hello.exe prints its message (GetStdHandle + WriteFile)" $false $_.Exception.Message
    Check "hello.exe exits with status 0" $false "not run"
}
# round 4: the runtime layer (HeapAlloc / HeapFree, WriteFile, ReadFile, ExitProcess).  PARTIAL: these four checks are all that is claimed for it.
try {
    $text = (& (Join-Path $dir 'heapdemo.exe') | Out-String)
    $status = $LASTEXITCODE
    Check "heapdemo.exe prints the sum computed in HeapAlloc memory" ($text.Trim() -eq 'sum of squares 0..9 = 285') "output: $text"
    Check "heapdemo.exe exits with status 0 (the sum was 285)" ($status -eq 0) "status $status"
} catch {
    Check "heapdemo.exe prints the sum computed in HeapAlloc memory" $false $_.Exception.Message
    Check "heapdemo.exe exits with status 0 (the sum was 285)" $false "not run"
}
try {
    $text = ('hello windows' | & (Join-Path $dir 'catdemo.exe') | Out-String)
    $status = $LASTEXITCODE
    # PowerShell appends a line end to the piped text (CRLF in Windows PowerShell 5.1: 15 bytes; LF in some versions: 14)
    Check "catdemo.exe echoes standard input (ReadFile) and counts it" (($text -match 'hello windows') -and ($text -match '(14|15) bytes')) "output: $text"
    Check "catdemo.exe exits with status 0" ($status -eq 0) "status $status"
} catch {
    Check "catdemo.exe echoes standard input (ReadFile) and counts it" $false $_.Exception.Message
    Check "catdemo.exe exits with status 0" $false "not run"
}
Write-Output "files are in $dir"
if ($pass -eq $total) {
    Write-Output "RESULT: PASS ($pass of $total checks)"
    exit 0
}
Write-Output "RESULT: FAIL ($pass of $total checks)"
exit 1
'''


def generated_files():
    out = Path(tempfile.mkdtemp(prefix="yumiscript-pe-"))
    for main in ("pe_main.yus", "winrt_main.yus"):
        subprocess.run([sys.executable, str(ROOT / "yumiscript.py"), "run", str(ROOT / "selfhost/native/targets/pe" / main), "--", str(out)], capture_output=True, text=True, check=True)
    return {name: (out / name).read_bytes() for name in ("exit42.exe", "hello.exe", "heapdemo.exe", "catdemo.exe")}


def render(files):
    text = TEMPLATE
    for key, name in (("EXIT42", "exit42.exe"), ("HELLO", "hello.exe"), ("HEAPDEMO", "heapdemo.exe"), ("CATDEMO", "catdemo.exe")):
        text = text.replace("@@SHA_%s@@" % key, hashlib.sha256(files[name]).hexdigest()).replace("@@B64_%s@@" % key, base64.b64encode(files[name]).decode())
    return text.replace("\r\n", "\n")


if __name__ == "__main__":
    (ROOT / "platform" / "verify_pe_on_windows.ps1").write_text(render(generated_files()), newline="\n")
    print("wrote platform/verify_pe_on_windows.ps1")
