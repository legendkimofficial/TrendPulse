# Register (or re-register) the Task Scheduler task "TrendPulseLive": every 15 minutes, no console
# window (wscript.exe + run_live_update_hidden.vbs), stopped after 10 minutes, a new run is skipped while
# one is still running. Runs as the current user only while logged on (no stored password).
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\register_live_task.ps1
# Check:
#   Get-ScheduledTask TrendPulseLive | Select-Object -Expand Actions
#   (Get-ScheduledTask TrendPulseLive).Settings.ExecutionTimeLimit      # PT10M
#   Get-ScheduledTaskInfo TrendPulseLive                                 # LastRunTime, LastTaskResult, NextRunTime
#   schtasks /Query /TN TrendPulseLive /V /FO LIST
# Run now: Start-ScheduledTask TrendPulseLive      Remove: Unregister-ScheduledTask TrendPulseLive -Confirm:$false
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$vbs = Join-Path $root "run_live_update_hidden.vbs"
if (-not (Test-Path $vbs)) { throw "missing $vbs" }
$action = New-ScheduledTaskAction -Execute "$env:WINDIR\System32\wscript.exe" -Argument "//B //NoLogo `"$vbs`"" -WorkingDirectory $root
$start = (Get-Date).AddMinutes(1)
$trigger = New-ScheduledTaskTrigger -Once -At $start -RepetitionInterval (New-TimeSpan -Minutes 15)
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 10) -MultipleInstances IgnoreNew `
    -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName "TrendPulseLive" -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description "Trend Pulse live update (hidden window, 10 min limit)" -Force | Out-Null
$t = Get-ScheduledTask -TaskName "TrendPulseLive"
"registered: " + $t.Actions[0].Execute + " " + $t.Actions[0].Arguments
"time limit: " + $t.Settings.ExecutionTimeLimit + "  instances: " + $t.Settings.MultipleInstances
"every:      " + $t.Triggers[0].Repetition.Interval + " from " + $t.Triggers[0].StartBoundary
