' Double-click launcher. It does not change Windows file associations or startup.
Option Explicit
Dim shell, folder, command
Set shell = CreateObject("WScript.Shell")
folder = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
command = "pyw.exe -3 """ & folder & "\server\jarvis_v1\desktop\__main__.py"" ""C:\Users\User\ClaudeWork\MAX\LocalBridge\.env"""
shell.Run command, 0, False
