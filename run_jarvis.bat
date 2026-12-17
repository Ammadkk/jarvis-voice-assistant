@echo off
rem Double-click to start Jarvis (no console window stays open).
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" -m jarvis %*
