# Makes the Android upload key once, on the owner's own computer, and puts it into the GitHub secrets.
# Run in PowerShell:  powershell -ExecutionPolicy Bypass -File deploy\android-key.ps1
# Needs: Git for Windows (its openssl) and GitHub CLI signed in (gh auth login). Nothing is printed or sent anywhere
# except the repository's own secrets. KEEP the folder it writes: without this key the app cannot be updated.
$ErrorActionPreference = 'Stop'
$repo = 'inbr4in-cmyk/one'
$dir = Join-Path $HOME 'one-english-android-key'
$p12 = Join-Path $dir 'upload.p12'
if (Test-Path $p12) { Write-Host "Ключ уже есть: $p12. Второй раз создавать нельзя."; exit 1 }
$openssl = (Get-Command openssl -ErrorAction SilentlyContinue).Source
if (-not $openssl) { $openssl = 'C:\Program Files\Git\usr\bin\openssl.exe' }
if (-not (Test-Path $openssl)) { Write-Host 'Не найден openssl. Установите Git for Windows.'; exit 1 }
if (-not (Get-Command gh -ErrorAction SilentlyContinue)) { Write-Host 'Не найден GitHub CLI (gh). Установите: winget install GitHub.cli, затем gh auth login'; exit 1 }
New-Item -ItemType Directory -Force $dir | Out-Null
$bytes = New-Object byte[] 24
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$pass = [Convert]::ToBase64String($bytes) -replace '[+/=]', 'x'
$key = Join-Path $dir 'key.pem'; $crt = Join-Path $dir 'cert.pem'
# openssl writes its progress to stderr; under 'Stop' Windows PowerShell 5.1 takes that for a failure
$ErrorActionPreference = 'Continue'
& $openssl req -x509 -newkey rsa:4096 -sha256 -days 10000 -nodes -keyout $key -out $crt -subj '/CN=One English/O=One English/C=KZ' 2>$null
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $key)) { Write-Host 'Ключ не создан (openssl req).'; exit 1 }
& $openssl pkcs12 -export -inkey $key -in $crt -name upload -out $p12 -passout "pass:$pass" 2>$null
$ErrorActionPreference = 'Stop'
Remove-Item $key
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $p12)) { Write-Host 'Ключ не создан (openssl pkcs12).'; exit 1 }
Set-Content -Path (Join-Path $dir 'password.txt') -Value $pass -NoNewline
# --body, not a pipe: Windows PowerShell adds a line break to piped text
gh secret set ANDROID_KEYSTORE_B64 --repo $repo --body ([Convert]::ToBase64String([IO.File]::ReadAllBytes($p12)))
gh secret set ANDROID_KEYSTORE_PASSWORD --repo $repo --body $pass
gh secret set ANDROID_KEY_ALIAS --repo $repo --body 'upload'
Write-Host "Готово. Ключ и пароль лежат в папке $dir. Сохраните копию этой папки в надёжном месте и никому не отправляйте."
