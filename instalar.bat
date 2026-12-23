@echo off
cd /d "%~dp0"
echo Criando ambiente Python...
python -m venv .venv
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install mcp
echo.
echo ==========================================================
echo Pronto. Com o FS2004 aberto e um voo carregado, rode:
echo    teste.bat
echo ==========================================================
pause
