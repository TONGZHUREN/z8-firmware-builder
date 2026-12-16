@echo off
setlocal
set "DIR=%~dp0"

rem 1) Bundled portable Python (preferred)
if exist "%DIR%python\python.exe" (
    set "PY=%DIR%python\python.exe"
    goto run
)

rem 2) System python (fallback)
set "PY=python"

:run
"%PY%" "%DIR%build_tool.pyw"
if errorlevel 1 pause
