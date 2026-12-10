# Собирает архив бота для переноса на сервер: код + .env + data (база и вход в Telegram).
# ВНИМАНИЕ: останавливает бота на этом компьютере. Бот должен работать только в одном месте,
# иначе Telegram и Altegio получат двойную обработку. После переноса не запускайте его здесь.
# Запуск:  powershell -ExecutionPolicy Bypass -File deploy\pack_for_server.ps1
# Только код (для обновления уже работающего сервера, бот здесь не трогается):  ... -CodeOnly
param([switch]$CodeOnly)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$out = Join-Path (Split-Path -Parent $repo) 'altegio-bot.tar.gz'
$tar = Join-Path $env:SystemRoot 'System32\tar.exe'  # встроенный tar Windows, не GNU tar из Git

if (-not $CodeOnly) {
  $stop = Join-Path (Split-Path -Parent $repo) 'work\deploy_auto.ps1'
  if (Test-Path $stop) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File $stop -Action Stop
  }
  $running = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match '\bbot\.py\b' }
  if ($running) { throw 'Бот на этом компьютере ещё работает. Остановите его и повторите.' }
}

$exclude = @('--exclude=./.venv', '--exclude=./.venv-codex-old', '--exclude=./.claude',
             '--exclude=__pycache__', '--exclude=*.pyc', '--exclude=./test_*.py', '--exclude=./.git')
if ($CodeOnly) { $exclude += @('--exclude=./data', '--exclude=./.env') }

if (Test-Path $out) { Remove-Item $out -Force -Confirm:$false }
Push-Location $repo
try { & $tar --no-fflags --no-xattrs --no-acls -czf $out @exclude . ; if ($LASTEXITCODE) { throw "tar завершился с кодом $LASTEXITCODE" } }
finally { Pop-Location }

$mb = [math]::Round((Get-Item $out).Length / 1MB, 1)
Write-Host "Архив готов: $out ($mb МБ)"
if (-not $CodeOnly) {
  Write-Host 'В архиве ключи (.env) и вход в Telegram: никому его не пересылайте, после переноса удалите.'
  Write-Host 'Бот на этом компьютере остановлен. Не запускайте его здесь, пока он работает на сервере.'
}
