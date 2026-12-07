' Trend Pulse live update without a console window: the Task Scheduler task "TrendPulseLive" runs
'   wscript.exe "<repo>\run_live_update_hidden.vbs"
' which starts run_live_update.bat hidden (window style 0) and waits for it, so the task's 10-minute
' execution time limit applies to the whole run. Exit code = the batch file's exit code.
' Register / check / remove: see scripts\register_live_task.ps1.
Option Explicit
Dim sh, fso, here
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = here
WScript.Quit sh.Run("""" & here & "\run_live_update.bat""", 0, True)
