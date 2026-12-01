@echo off
rem Fast 4G repeat collection: every training site loaded 3 times on Fast 4G, same day (about 2.5 hours).
rem Before running: plug the laptop in, close heavy programs (WSL: "wsl --shutdown").
rem Re-running resumes where it stopped; results go to collected\fast4g_repeats\.
cd /d "%~dp0"
python check_connection.py
if errorlevel 1 (
    echo.
    echo Check failed, collection NOT started. Fix the problems above and run this file again.
    pause
    exit /b 1
)
python collect.py --urls urls.txt --networks Fast_4G --variants baseline --cpus cpu_1x --caches cold --repeats 3 --keep-awake --out collected/fast4g_repeats/runs.csv
python fast4g_median.py
pause
