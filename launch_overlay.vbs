Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
backendDir = scriptDir & "\backend"
pythonwExe = backendDir & "\.venv\Scripts\pythonw.exe"
overlayScript = backendDir & "\overlay_app.py"

shell.CurrentDirectory = backendDir
shell.Run """" & pythonwExe & """ """ & overlayScript & """", 1, False
