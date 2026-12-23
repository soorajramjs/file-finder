@echo off
title File Finder
cd /d "%~dp0"
python -m finder serve --open
if errorlevel 1 pause
