@echo off
chcp 65001 >nul

for /f "tokens=*" %%i in ('dir /s /b "%USERPROFILE%\AppData\Roaming\Python\Python314\Scripts\pyinstaller.exe" 2^>nul') do set PYINSTALLER=%%i

if not defined PYINSTALLER (
    python -m pip install pyinstaller
    for /f "tokens=*" %%i in ('dir /s /b "%USERPROFILE%\AppData\Roaming\Python\Python314\Scripts\pyinstaller.exe" 2^>nul') do set PYINSTALLER=%%i
)

copy ..\DSUploader.py . >nul

for /f "tokens=*" %%i in ('python -c "import whisper; import os; print(os.path.dirname(whisper.__file__))"') do set WHISPER_PATH=%%i

"%PYINSTALLER%" --onefile ^
                --console ^
                --name "UIS_Call_Downloader" ^
                --add-data "config.yaml;." ^
                --add-data "../DSUploader.py;." ^
                --add-data "%WHISPER_PATH%\assets\mel_filters.npz;whisper\assets" ^
                --hidden-import DSUploader ^
                --hidden-import whisper ^
                --hidden-import whisper.assets ^
                --collect-all whisper ^
                --paths .. ^
                --paths . ^
                main.py

del DSUploader.py >nul 2>&1

echo.
pause