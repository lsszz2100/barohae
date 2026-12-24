' Starts Barohae without a console window. The first time, setup.bat shows its progress.
Set files = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = files.GetParentFolderName(WScript.ScriptFullName)
python = shell.CurrentDirectory & "\.venv\Scripts\pythonw.exe"
If Not files.FileExists(python) Then shell.Run "setup.bat", 1, True
If files.FileExists(python) Then shell.Run """" & python & """ -m barohae", 0, False
