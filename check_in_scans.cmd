@echo off
python "%~dp0scripts\scanning_menu.py" --operator
if errorlevel 1 pause
