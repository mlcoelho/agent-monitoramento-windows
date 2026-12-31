@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %ERRORLEVEL%==0 (
  py -3 escritorio\server.py
) else (
  python escritorio\server.py
)
