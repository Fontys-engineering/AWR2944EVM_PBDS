@echo off
cd /d "%~dp0"
echo ========================================================
echo   Launching TI Radar Visualizer (Cartesian / diagnostic / ADC1)
echo ========================================================
echo ADC1 uses ../FREAK/DIFFER_campaign/cfg/plasma_capture.cfg by default.
echo For another radar profile: start_live.bat --adc-cfg "C:\path\radar.cfg"
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -u radar_visualizer.py --mode live --host 0.0.0.0 --port 7 --web-port 8080 %*
) else (
    python -u radar_visualizer.py --mode live --host 0.0.0.0 --port 7 --web-port 8080 %*
)
if errorlevel 1 echo Visualizer stopped with an error. Keep this window open and read the message above.
pause
