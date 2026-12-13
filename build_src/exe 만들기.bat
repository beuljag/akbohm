@echo off
chcp 65001 >nul
rem 화면(index.html 등)이나 코드를 고친 뒤 이 파일을 두 번 누르면 악보함.exe 를 다시 만든다.
cd /d "%~dp0.."
python -m pip install --quiet --disable-pip-version-check pyinstaller pystray pillow pypdf
python build_src\make_icon.py
python -m PyInstaller --noconfirm --clean --onefile --windowed --name 악보함 --icon "%cd%\icon.ico" ^
  --add-data "%cd%\index.html;." --add-data "%cd%\tokens.css;." --add-data "%cd%\icon.png;." ^
  --hidden-import pystray._win32 --exclude-module pygame --exclude-module numpy --exclude-module matplotlib ^
  --distpath build_src\dist --workpath build_src\work --specpath build_src app.py
copy /y build_src\dist\악보함.exe 악보함.exe
rmdir /s /q build_src\dist build_src\work
echo 완료: 악보함.exe
pause
