@echo off
cd /d "%~dp0"
start "" http://127.0.0.1:8741/
python app.py