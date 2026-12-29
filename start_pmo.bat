@echo off
rem Starts the ClinMax PMO on http://localhost:8790 . Keep this window open while people use the system.
cd /d "%~dp0"
".venv\Scripts\python.exe" manage.py migrate --noinput
".venv\Scripts\python.exe" manage.py serve --host 0.0.0.0 --port 8790
pause
