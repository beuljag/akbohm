@echo off
chcp 65001 >nul
title 악보함
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python 이 없어요. https://www.python.org 에서 설치할 때 "Add python.exe to PATH" 를 꼭 체크하세요.
  pause
  exit /b
)
python -c "import pypdf" 2>nul || python -m pip install --quiet --disable-pip-version-check pypdf
python server.py
pause
