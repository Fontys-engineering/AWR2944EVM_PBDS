@echo off
echo ========================================================
echo   Running Verification Test Suite
echo ========================================================
echo.
echo [1/2] Running Python Protocol & Integration Tests...
python test_radar_visualizer.py
echo.
echo [2/2] Running Headless Node.js UI Contract Tests...
node test_ui_views.js
echo.
echo ========================================================
echo   All Tests Complete!
echo ========================================================
pause
