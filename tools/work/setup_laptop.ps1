# Установка бота Altegio на этот ноутбук. Бота НЕ запускает.
$ErrorActionPreference = 'Stop'
$root = Join-Path $HOME 'Documents\altegio-bot'
$repo = Join-Path $root 'repo'
$work = Join-Path $root 'work'

function Refresh-Path {
  $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')
}
function Find-Python {
  foreach ($cmd in @('py -3', 'python')) {
    $exe, $arg = $cmd.Split(' ')
    if (Get-Command $exe -ErrorAction SilentlyContinue) {
      $ok = & $exe @($arg | Where-Object {$_}) -c "import sys; print(int(sys.version_info >= (3,11)))" 2>$null
      if ($ok -eq '1') { return $cmd }
    }
  }
  return $null
}

# 1. Python 3.11+ и Git
if (-not (Find-Python)) {
  Write-Host 'Python 3.11+ не найден, ставлю через winget...'
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  Refresh-Path
}
$py = Find-Python
if (-not $py) { throw 'Python 3.11+ так и не найден. Закройте окно, откройте PowerShell заново и запустите скрипт ещё раз.' }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
  Write-Host 'Git не найден, ставлю через winget...'
  winget install -e --id Git.Git --accept-package-agreements --accept-source-agreements
  Refresh-Path
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'Git так и не найден. Откройте PowerShell заново и запустите скрипт ещё раз.' }

# 2. Папки и клон
if (Test-Path $repo) { throw "Папка $repo уже существует. Переименуйте или удалите её и запустите снова." }
New-Item -ItemType Directory -Force -Path $root, $work | Out-Null
git clone --branch main https://github.com/bozz-bit/altegio-bot2.git $repo
if ($LASTEXITCODE -ne 0) { throw 'git clone не удался' }
Copy-Item (Join-Path $repo 'tools\work\deploy_auto.ps1') $work
Set-Location $repo

# 3. Виртуальное окружение и зависимости
$exe, $arg = $py.Split(' ')
& $exe @($arg | Where-Object {$_}) -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'pip install не удался' }

# 4. Заготовка .env и папки data
New-Item -ItemType Directory -Force -Path data | Out-Null
if (-not (Test-Path .env)) { Copy-Item .env.example .env }

# 6. Тесты
& .\.venv\Scripts\python.exe -m unittest discover -q
if ($LASTEXITCODE -ne 0) { Write-Host 'ВНИМАНИЕ: часть тестов упала (см. вывод выше).' -ForegroundColor Yellow }
else { Write-Host 'Тесты прошли.' -ForegroundColor Green }

Write-Host ''
Write-Host "Готово. Бот лежит в $repo"
Write-Host 'Сейчас откроется .env в Блокноте: впишите ключи и сохраните. Не пересылайте их в чат.'
notepad .env
