@echo off
chcp 65001 > nul
setlocal

set "ROOT=%~dp0"
set "PYTHONPATH=%ROOT%hyram-master\src;%ROOT%hyram-master\gui\src;%ROOT%"
cd /d "%ROOT%hyram-master"

py -3 --version > nul 2> nul
if not errorlevel 1 (
    py -3 -m hyramgui.main
) else (
    python -m hyramgui.main
)

if errorlevel 1 (
    echo.
    echo HyRAM-KR 실행에 실패했습니다. 실행_안내.md의 설치 절차를 확인하세요.
    pause
)

endlocal
