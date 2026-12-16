@echo off
REM ============================================================
REM  avvia.bat  -  NobuTelegramUploader
REM  Nobuscimmia / artianova
REM  Avvia l'app senza finestra console (usa pythonw se presente)
REM ============================================================

cd /d "%~dp0"

REM Preferisci pythonw (nessuna console). Fallback su python.
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "nobu_telegram_uploader.py"
    goto :eof
)

where python >nul 2>&1
if %errorlevel%==0 (
    python "nobu_telegram_uploader.py"
    goto :eof
)

echo.
echo [ERRORE] Python non trovato nel PATH.
echo Installa Python da https://python.org e riprova,
echo oppure usa l'eseguibile compilato con build.py.
echo.
pause
