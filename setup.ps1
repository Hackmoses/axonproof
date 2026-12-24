# Installs everything into this folder (delete the folder to remove it) and adds the axonproof command. Run it again if you move the folder.
# powershell -ExecutionPolicy Bypass -File setup.ps1
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:PYTHONUTF8 = '1'
$bin = "$env:USERPROFILE\.local\bin"
$env:Path = "$bin;$env:Path"
function Run { $exe, $rest = $args; & $exe @rest; if ($LASTEXITCODE) { throw "This step failed: $args" } }   # PowerShell carries on after a failed program otherwise
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression }
Run uv python install 3.12
Run uv venv --clear --python 3.12 env
Run uv pip install --python env\Scripts\python.exe -r requirements.lock   # exact version of every package
Run env\Scripts\python.exe nerve.py --test
Run env\Scripts\python.exe review.py --test
Run env\Scripts\python.exe axonproof.py test
Run env\Scripts\python.exe nerve.py --models   # about 680 MB, only the first time
New-Item -ItemType Directory -Force $bin | Out-Null
$cmd = "$bin\axonproof.cmd"
Set-Content -Encoding Default $cmd "@echo off`r`nset PYTHONUTF8=1`r`n`"$PSScriptRoot\env\Scripts\python.exe`" `"$PSScriptRoot\axonproof.py`" %*"
try { uv tool update-shell 2>&1 | Out-Null } catch { }   # so that a new window finds the command
$desktop = [Environment]::GetFolderPath('Desktop')
if ($desktop) { $s = (New-Object -ComObject WScript.Shell).CreateShortcut("$desktop\AxonProof.lnk"); $s.TargetPath = $cmd; $s.Save() }
Write-Host 'Setup finished. Double-click AxonProof on your Desktop, or open a new PowerShell window and type: axonproof'
