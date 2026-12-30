' Starts the netplot agent with no window (used by the NetplotAgent scheduled task).
' Agent console output is appended to agent.log next to this script.
' "nopause" stops run-agent.bat waiting for a keypress when the agent exits.
Set fso = CreateObject("Scripting.FileSystemObject")
base = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = base
sh.Run "cmd /c """ & base & "\run-agent.bat"" nopause >> """ & base & "\agent.log"" 2>&1", 0, False