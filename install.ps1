# powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/Hackmoses/axonproof/main/install.ps1 | iex"
# Installs AxonProof, or updates it, in the folder axonproof of your user. Images, results and reviews are never touched.
$ErrorActionPreference = 'Stop'
$new = Join-Path $env:TEMP "axonproof_$PID"
New-Item -ItemType Directory -Force $new, "$env:USERPROFILE\axonproof" | Out-Null
try {
  Invoke-WebRequest -UseBasicParsing https://github.com/Hackmoses/axonproof/archive/refs/heads/main.zip -OutFile "$new\a.zip"
  Expand-Archive "$new\a.zip" $new
  Copy-Item -Recurse -Force "$new\axonproof-main\*" "$env:USERPROFILE\axonproof"
} finally { Remove-Item -Recurse -Force $new }
powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\axonproof\setup.ps1"
