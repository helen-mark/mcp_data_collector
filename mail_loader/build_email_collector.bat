@echo off
chcp 65001
title Build Email Collector EXE

:: ==========================================
:: УКАЖИТЕ ПУТЬ К ВАШЕМУ PYTHON
:: ==========================================
set PYTHON_PATH=C:\Users\%USERNAME%\AppData\Local\Programs\Python\Python311\python.exe
set PYTHON_PACKAGES=C:\Users\%USERNAME%\AppData\Local\Programs\Python\Python311\Lib\site-packages

:: Альтернативный путь для системного Python
if not exist "%PYTHON_PATH%" (
    set PYTHON_PATH=C:\Python311\python.exe
    set PYTHON_PACKAGES=C:\Python311\Lib\site-packages
)

:: Проверяем существование Python
if not exist "%PYTHON_PATH%" (
    echo [ERROR] Python 3.11 не найден!
    echo.
    echo Пожалуйста, укажите правильный путь к Python в начале скрипта.
    echo Или используйте команду 'where python' для поиска.
    echo.
    pause
    exit /b 1
)

echo ==========================================
echo    Сборка Email Collector в EXE
echo    Используется: %PYTHON_PATH%
echo ==========================================
echo.

:: 1. УСТАНОВКА ЗАВИСИМОСТЕЙ
echo 1. Установка зависимостей...
echo.

:: Обновляем pip
"%PYTHON_PATH%" -m pip install --upgrade pip --quiet

:: Установка необходимых пакетов
echo    Установка pandas...
"%PYTHON_PATH%" -m pip install pandas --quiet

echo    Установка pyyaml...
"%PYTHON_PATH%" -m pip install pyyaml --quiet

echo    Установка requests...
"%PYTHON_PATH%" -m pip install requests --quiet

echo    Установка pandas и numpy...
"%PYTHON_PATH%" -m pip install pandas numpy --quiet

echo    Установка openpyxl (для Excel)... 
"%PYTHON_PATH%" -m pip install openpyxl --quiet

echo    Установка python-dotenv...
"%PYTHON_PATH%" -m pip install python-dotenv --quiet

echo    Установка schedule...
"%PYTHON_PATH%" -m pip install schedule --quiet

echo    Установка beautifulsoup4 и lxml (для очистки HTML)...
"%PYTHON_PATH%" -m pip install beautifulsoup4 lxml --quiet

echo    Установка pyinstaller...
"%PYTHON_PATH%" -m pip install pyinstaller --quiet

echo    Установка pyinstaller...
"%PYTHON_PATH%" -m pip install boto3 --quiet

echo    Установка chardet для определения кодировок...
"%PYTHON_PATH%" -m pip install chardet --quiet

echo    Зависимости установлены.
echo.

:: 2. ОЧИСТКА СТАРЫХ СБОРОК
echo 2. Очистка предыдущих сборок...
if exist "dist\" rmdir /s /q "dist"
if exist "build\" rmdir /s /q "build"
if exist "EmailCollector_Portable\" rmdir /s /q "EmailCollector_Portable"
if exist "__pycache__" rmdir /s /q "__pycache__"
echo    Готово.
echo.

:: 3. СОЗДАНИЕ EXE
echo 3. Создание EXE файла (может занять несколько минут)...
echo.

"%PYTHON_PATH%" -m PyInstaller --onefile ^
  --name EmailCollector ^
  --paths "%PYTHON_PACKAGES%" ^
  --add-data "config.yaml;." ^
  --hidden-import yaml ^
  --hidden-import imaplib ^
  --hidden-import email ^
  --hidden-import email.header ^
  --hidden-import email.utils ^
  --hidden-import pandas ^
  --hidden-import requests ^
  --hidden-import dotenv ^
  --hidden-import schedule ^
  --hidden-import datetime ^
  --add-data "../DSUploader.py;." ^
  --hidden-import DSUploader ^
  --collect-all pandas ^
  cli.py

:: 4. ПРОВЕРКА РЕЗУЛЬТАТА
if not exist "dist\EmailCollector.exe" (
    echo [ERROR] Сборка не удалась!
    echo.
    echo Пробуем альтернативный вариант (onedir)...
    
    "%PYTHON_PATH%" -m PyInstaller --onedir ^
      --name EmailCollector ^
      --paths "%PYTHON_PACKAGES%" ^
      --add-data "config.yaml;." ^
      --hidden-import yaml ^
      --hidden-import imaplib ^
      --hidden-import email ^
      --hidden-import pandas ^
      --hidden-import requests ^
      --collect-all pandas ^
      cli.py
    
    if not exist "dist\EmailCollector\EmailCollector.exe" (
        echo [CRITICAL ERROR] Сборка полностью провалилась.
        goto :build_failed
    ) else (
        set EXE_PATH=dist\EmailCollector\EmailCollector.exe
        echo    EXE создан в папке 'onedir'.
    )
) else (
    set EXE_PATH=dist\EmailCollector.exe
    echo    EXE успешно создан.
)

:: Показываем размер файла
for %%F in ("%EXE_PATH%") do (
    set /a size_mb=%%~zF / 1048576
    echo    Размер: %%size_mb%% MB
)
echo.

:: 5. СОЗДАНИЕ ПОРТАТИВНОГО ПАКЕТА
echo 4. Создание портативного пакета...

:: Создаем папку для портативной версии
if exist "EmailCollector_Portable\" rmdir /s /q "EmailCollector_Portable"
mkdir EmailCollector_Portable

:: Копируем EXE
copy "%EXE_PATH%" "EmailCollector_Portable\" >nul

:: Создаем пример config.yaml
(
echo # Email Collector Configuration
echo # ============================
echo.
echo imap:
echo   server: outlook.office365.com
echo   port: 993
echo   username: "your_email"
echo   password: "your_app_password"
echo   use_ssl: true
echo.
echo email_filter:
echo   # Option 1: Fetch from specific date
echo   # last_day: "01.01.2024"
echo   # days_back: 7
echo.
echo   # Option 2: Fetch last N days
echo   days_back: 30
echo   folders: ["INBOX"]
echo   include_attachments: false
echo   only_unread: false
echo   from_addresses: []
echo   subject_keywords: []
echo.
echo datasphere:
echo   folder_id: "your_folder_id"
echo   oauth_token: "your_oauth_token"
) > "EmailCollector_Portable\config.yaml"

:: Создаем README
(
echo Email Collector - Портативная версия
echo ====================================
echo.
echo Как использовать:
echo 1. Отредактируйте файл config.yaml
echo    - Укажите ваш IMAP сервер и логин/пароль
echo    - Настройте фильтры для писем
echo.
echo 2. Запустите EmailCollector.exe
echo.
echo 3. Результаты:
echo    - test_fetch.csv - собранные письма
echo    - email_collector.log - лог выполнения
) > "EmailCollector_Portable\README.txt"

:: Создаем RUN.bat для удобного запуска
(
echo @echo off
echo chcp 65001
echo title Email Collector
echo.
echo echo ====================================
echo echo      Email Collector
echo echo ====================================
echo echo.
echo echo Проверка config.yaml...
echo if not exist config.yaml (
echo     echo [ERROR] config.yaml не найден!
echo     echo.
echo     echo Создайте config.yaml из примера в README.txt
echo     echo.
echo     pause
echo     exit /b 1
echo )
echo.
echo echo Запуск сбора почты...
echo echo.
echo EmailCollector.exe
echo.
echo pause
) > "EmailCollector_Portable\RUN.bat"

echo    Портативная папка 'EmailCollector_Portable' создана.
echo.

:: 6. ФИНАЛЬНЫЙ ОТЧЕТ
echo ==========================================
echo    ✅ СБОРКА ЗАВЕРШЕНА!
echo ==========================================
echo.
echo 📁 Портативный пакет: EmailCollector_Portable
echo.
echo Содержимое папки:
dir /b EmailCollector_Portable
echo.
echo 🚀 Инструкция:
echo   1. Откройте папку EmailCollector_Portable
echo   2. Отредактируйте config.yaml
echo   3. Запустите RUN.bat (или EmailCollector.exe)
echo.
pause
exit /b 0

:build_failed
echo.
echo ==========================================
echo    ❌ СБОРКА ПРОВАЛИЛАСЬ
echo ==========================================
echo.
echo Возможные причины:
echo 1. Неверный путь к Python
echo 2. Ошибки в коде main.py
echo 3. Не хватает прав на запись
echo.
echo Попробуйте запустить от имени Администратора
echo.
pause
exit /b 1