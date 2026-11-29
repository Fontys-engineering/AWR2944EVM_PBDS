@echo off
echo ========================================================
echo   Launching TI Radar Cartesian Visualizer (PCAP Replay)
echo ========================================================
python radar_visualizer.py --mode pcap --pcap ethernetTestData.pcapng --web-port 8080
pause
