@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe update_prices.py
if errorlevel 1 (
    pause
    exit /b 1
)
git add ref_prices.csv
git commit -m "prices"
git pull --rebase
git push
pause
