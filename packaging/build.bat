@echo off
REM ============================================================
REM  Build Forza Horizon Car Tracker into a single .exe
REM  (run from anywhere; this jumps to the project root first)
REM ============================================================
cd /d "%~dp0\.."

echo Installing / updating PyInstaller...
".venv\Scripts\python.exe" -m pip install --upgrade pyinstaller

echo.
echo Building executable...
".venv\Scripts\python.exe" -m PyInstaller ^
  --noconfirm ^
  --onefile ^
  --windowed ^
  --name "Forza Car Tracker" ^
  --icon "assets\icon.ico" ^
  --add-data "data\cars.json;." ^
  --add-data "data\cars_fh5.json;." ^
  --add-data "assets\image.png;." ^
  --add-data "assets\icon.ico;." ^
  "src\forza_car_tracker.py"

echo.
echo ============================================================
echo  Done! Your program is here:
echo     dist\Forza Car Tracker.exe
echo ============================================================
echo  (owned_fh6.json, tags_fh6.json, settings.json and web_access.json
echo   are created next to the .exe when you run it - that is where your
echo   progress is saved.)
echo.
pause
