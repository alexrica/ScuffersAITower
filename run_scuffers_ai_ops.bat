@echo off
setlocal

title Scuffers AI Ops Control Tower

echo ==========================================
echo  Scuffers AI Ops Control Tower Launcher
echo ==========================================
echo.

REM Go to the folder where this .bat file is located
cd /d "%~dp0"

REM Check app.py exists
if not exist "app.py" (
    echo ERROR: No encuentro app.py en esta carpeta.
    echo.
    echo Coloca este archivo .bat dentro de la carpeta scuffers_ai_ops
    echo y vuelve a ejecutarlo.
    echo.
    pause
    exit /b 1
)

REM Find Python
where python >nul 2>nul
if %errorlevel% equ 0 (
    set PYTHON_CMD=python
) else (
    where py >nul 2>nul
    if %errorlevel% equ 0 (
        set PYTHON_CMD=py
    ) else (
        echo ERROR: Python no esta instalado o Windows no lo detecta.
        echo.
        echo Instala Python desde:
        echo https://www.python.org/downloads/
        echo.
        echo IMPORTANTE: marca la casilla "Add Python to PATH" durante la instalacion.
        echo.
        pause
        exit /b 1
    )
)

echo Usando Python: %PYTHON_CMD%
echo.

REM Create virtual environment if needed
if not exist "venv\Scripts\python.exe" (
    echo Creando entorno virtual...
    %PYTHON_CMD% -m venv venv
    if %errorlevel% neq 0 (
        echo.
        echo ERROR: No se pudo crear el entorno virtual.
        echo Revisa que Python este instalado correctamente.
        echo.
        pause
        exit /b 1
    )
) else (
    echo Entorno virtual encontrado.
)

echo.
echo Activando entorno virtual...
call "venv\Scripts\activate.bat"

if %errorlevel% neq 0 (
    echo.
    echo ERROR: No se pudo activar el entorno virtual.
    echo.
    pause
    exit /b 1
)

echo.
echo Actualizando pip...
python -m pip install --upgrade pip

echo.
echo Instalando dependencias...
pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo.
    echo ERROR: Fallo instalando dependencias desde requirements.txt
    echo.
    pause
    exit /b 1
)

echo.
echo Lanzando Streamlit...
echo Si no se abre el navegador, entra en: http://localhost:8501
echo.
streamlit run app.py

echo.
echo App cerrada.
pause
