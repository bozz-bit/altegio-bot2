param([ValidateSet('Stop','Start')][string]$Action)
$ErrorActionPreference='Stop'
$taskRoot=Split-Path -Parent $PSScriptRoot
$project=Join-Path $taskRoot 'repo'
$taskPython=Join-Path $project '.venv\Scripts\python.exe'
$record=Join-Path $PSScriptRoot 'bot_process.json'
Set-Location -LiteralPath $project
if($Action -eq 'Stop') {
  $inflight=& $taskPython -X utf8 -c "import sqlite3; db=sqlite3.connect('data/bot.sqlite3'); print(db.execute('SELECT COUNT(*) FROM executions WHERE state IN (?,?)',('started','recovering')).fetchone()[0])"
  if($LASTEXITCODE -ne 0 -or [int]$inflight -ne 0){throw 'An operation is in progress; wait for completion.'}
  $botRecord=Get-Content -LiteralPath $record -Raw | ConvertFrom-Json
  $taskProcess=Get-CimInstance Win32_Process -Filter "ProcessId=$($botRecord.pid)"
  if($taskProcess) {
    if($taskProcess.ExecutablePath -ne $taskPython -or $taskProcess.CommandLine -notmatch '\bbot\.py\b'){throw 'Process identity mismatch'}
    & taskkill.exe /PID $botRecord.pid /T /F
    if($LASTEXITCODE -ne 0){throw 'Could not stop old bot'}
  }
  Write-Output 'BOT_STOPPED'
} else {
  $already=Get-CimInstance Win32_Process | Where-Object {$_.ExecutablePath -eq $taskPython -and $_.CommandLine -match '\bbot\.py\b'}
  if($already){throw 'This bot is already running'}
  $stdout=Join-Path $PSScriptRoot 'bot.stdout.log'
  $stderr=Join-Path $PSScriptRoot 'bot.stderr.log'
  $taskProcess=Start-Process -FilePath $taskPython -ArgumentList @('-u','bot.py') -WorkingDirectory $project -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
  @{pid=$taskProcess.Id;project=$project;started=(Get-Date).ToString('o')} | ConvertTo-Json | Set-Content -LiteralPath $record -Encoding utf8
  for($attempt=0;$attempt -lt 20;$attempt++) {
    Start-Sleep -Seconds 1
    if($taskProcess.HasExited){throw 'Bot exited during startup'}
    $log=Get-Content -LiteralPath $stderr -Raw -ErrorAction SilentlyContinue
    if($log -match 'Run polling for bot'){Write-Output 'BOT_POLLING';exit 0}
  }
  throw 'Bot polling not observed'
}
