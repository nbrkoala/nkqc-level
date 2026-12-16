@echo off
chcp 65001 >nul
cd /d "%~dp0"
python -m nkqctone gui
if errorlevel 1 pause
