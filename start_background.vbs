Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "D:\Study support\study-hub"
WshShell.Run """D:\Study support\study-hub\venv\Scripts\pythonw.exe"" tray_app.py", 0, False