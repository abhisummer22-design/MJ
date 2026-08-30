@echo off
setlocal EnableDelayedExpansion

REM ============================================================
REM  MJ - Stop
REM  Shuts down whatever MJ started: the engine (spawned by the
REM  Tauri app itself) on the API port, and the Tauri app's
REM  embedded dev server on the UI port.
REM
REM  Only processes that are actually LISTENING on those two
REM  ports are stopped. No blanket "kill every python / node".
REM
REM  This never touches the MJ AI Gateway on port 8000. That is a
REM  separate service with its own lifecycle - start and stop it
REM  from its own project.
REM ============================================================

pushd "%~dp0"

set "ENGINE_PORT=8765"
set "UI_PORT=1420"

if exist ".env" (
    for /f "usebackq tokens=1,* delims==" %%a in (".env") do (
        if /i "%%a"=="APP_PORT" set "ENGINE_PORT=%%b"
    )
)
for /f "tokens=* delims= " %%p in ("!ENGINE_PORT!") do set "ENGINE_PORT=%%p"

echo.
echo ===============================================
echo   MJ - stopping
echo ===============================================
echo.

set "STOPPED=0"

call :stop_port !ENGINE_PORT! "MJ Engine"
call :stop_port %UI_PORT% "MJ Desktop UI"

REM Close the leftover console window that start.bat itself opened, and its full
REM process tree (pnpm -> tauri-cli -> the compiled app -> the engine it spawned).
REM The [mj-launcher] tag is matched exactly and with no wildcard, so this can
REM never reach a window belonging to another program - the AI gateway included.
taskkill /F /T /FI "WINDOWTITLE eq MJ Desktop [mj-launcher]" >nul 2>&1

echo.
if "!STOPPED!"=="0" (
    echo   Nothing was running on ports !ENGINE_PORT! or %UI_PORT%.
) else (
    echo   MJ stopped.
)
echo ===============================================
echo.

popd
endlocal
exit /b 0

REM ------------------------------------------------------------
REM  Helper: stop the process LISTENING on port %1, labelled %2
REM ------------------------------------------------------------
:stop_port
set "TARGET_PORT=%~1"
set "LABEL=%~2"
set "FOUND=0"

for /f "tokens=5" %%p in ('netstat -ano ^| findstr /c:"LISTENING" ^| findstr /c:":%TARGET_PORT% "') do (
    if not "%%p"=="0" (
        set "FOUND=1"
        set "STOPPED=1"
        echo [STOP]  %LABEL% - port %TARGET_PORT%, PID %%p
        taskkill /F /T /PID %%p >nul 2>&1
        if !errorlevel! equ 0 (
            echo [OK]    PID %%p stopped.
        ) else (
            echo [WARN]  Could not stop PID %%p. It may have exited already,
            echo         or it belongs to another user and needs an elevated prompt.
        )
    )
)

if "!FOUND!"=="0" echo [SKIP]  %LABEL% - nothing listening on port %TARGET_PORT%.
exit /b 0
