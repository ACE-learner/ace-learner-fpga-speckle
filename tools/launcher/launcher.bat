@echo off
rem YOLOv4-Tiny speckle FPGA - GUI launcher (repo edition)
rem Opens tools\launcher\launcher_gui.py with pythonw (no console window).
setlocal
where pythonw.exe >nul 2>nul
if errorlevel 1 (
  echo [ERROR] pythonw.exe not found in PATH.
  echo         Install Python 3.8+ and tick "Add python.exe to PATH" during install.
  pause
  exit /b 1
)
start "" pythonw "%~dp0launcher_gui.py"
exit /b 0
