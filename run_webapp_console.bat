@echo off
chcp 65001 >nul
python "%~dp0run_webapp.py" %*
