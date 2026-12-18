@echo off
setlocal
set "PYTHON=python"
"%PYTHON%" -m wealth_agent %*
set "CODE=%ERRORLEVEL%"
endlocal & exit /b %CODE%
