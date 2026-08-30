@echo off
setlocal EnableDelayedExpansion

REM ============================================================
REM  MJ - Start
REM  Launches the real Tauri desktop app window. The Tauri app
REM  spawns the MJ engine (FastAPI) itself on startup and hands
REM  it a matching session token - see below.
REM
REM  Run stop.bat to shut everything down.
REM
REM  Why a Tauri window and not a browser tab, and why the engine
REM  is no longer started separately here: the desktop app requires
REM  an X-MJ-Token header on every request. That token only reaches
REM  the frontend through Tauri's native bridge
REM  (invoke("get_session_token")), which does not exist in a plain
REM  browser tab. And Tauri's own engine-launcher (src-tauri/src/
REM  engine.rs) generates that token itself and passes it to the
REM  engine process it spawns - if this script started the engine
REM  separately instead, the two sides would end up with two
REM  different, non-matching tokens and every request would 401.
REM ============================================================

pushd "%~dp0"

set "ENGINE_PORT=8765"
set "UI_PORT=1420"

REM Read APP_PORT from .env if present, so the ports stay in one place.
if exist ".env" (
    for /f "usebackq tokens=1,* delims==" %%a in (".env") do (
        if /i "%%a"=="APP_PORT" set "ENGINE_PORT=%%b"
    )
)
REM Strip any trailing whitespace the .env line may carry.
for /f "tokens=* delims= " %%p in ("!ENGINE_PORT!") do set "ENGINE_PORT=%%p"

echo.
echo ===============================================
echo   MJ - starting
echo   Engine port : !ENGINE_PORT!  (started by the Tauri app itself)
echo   UI port     : %UI_PORT%
echo ===============================================
echo.

REM ------------------------------------------------------------
REM  Preflight
REM ------------------------------------------------------------
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Python virtual environment not found at .venv
    echo         Create it first, for example:  uv sync
    goto :fail
)

if not exist "apps\mj-engine\mj\main.py" (
    echo [ERROR] Engine source not found at apps\mj-engine\mj\main.py
    goto :fail
)

if not exist "apps\desktop\node_modules" (
    echo [ERROR] Desktop dependencies not installed. Run: pnpm install
    goto :fail
)

REM ------------------------------------------------------------
REM  Desktop app - real Tauri window (see header). This also
REM  brings the engine up as a side effect once the window opens.
REM ------------------------------------------------------------
if not exist "apps\desktop\src-tauri\target\debug" (
    echo [INFO]  First launch compiles the Rust/Tauri shell - this can take
    echo         several minutes. Later launches are fast, the build is cached.
)

call :is_port_busy %UI_PORT%
if "!PORT_BUSY!"=="1" (
    echo [SKIP]  Something is already listening on port %UI_PORT%.
    echo         If that is a plain browser tab left over from before, close it -
    echo         it will never authenticate. Run stop.bat and start.bat again
    echo         for a clean Tauri window.
) else (
    echo [START] MJ Desktop app (Tauri window)
    REM The [mj-launcher] tag makes this window uniquely identifiable, so stop.bat
    REM can close it without matching any other window on the machine.
    start "MJ Desktop [mj-launcher]" cmd /k "cd /d "%CD%" && pnpm --filter @mj/desktop tauri dev"
)

echo [WAIT]  Waiting for the embedded dev server...
set "UI_READY=0"
for /l %%i in (1,1,40) do (
    if "!UI_READY!"=="0" (
        curl -s -m 2 "http://localhost:%UI_PORT%" >nul 2>&1
        if !errorlevel! equ 0 (
            set "UI_READY=1"
        ) else (
            REM ping is used as the sleep: unlike timeout it works when stdin is redirected.
            ping -n 2 127.0.0.1 >nul
        )
    )
)

if "!UI_READY!"=="1" (
    echo [OK]    Dev server is up.
) else (
    echo [ERROR] Dev server did not respond within 40 seconds.
    echo         Check the "MJ Desktop" window for the reason.
    goto :done
)

echo [WAIT]  Waiting for the engine ^(Tauri spawns it after the window opens^)...
set "ENGINE_READY=0"
for /l %%i in (1,1,30) do (
    if "!ENGINE_READY!"=="0" (
        curl -s -m 2 "http://127.0.0.1:!ENGINE_PORT!/health" >nul 2>&1
        if !errorlevel! equ 0 (
            set "ENGINE_READY=1"
        ) else (
            ping -n 2 127.0.0.1 >nul
        )
    )
)

if "!ENGINE_READY!"=="1" (
    echo [OK]    Engine is healthy.
) else (
    echo [INFO]  Engine not up yet after 30s - normal on a first launch still
    echo         compiling Rust. Check the "MJ Desktop" window; the engine
    echo         starts automatically once that build finishes.
)

:done
echo.
echo ===============================================
echo   MJ Desktop window is starting.
echo   Engine : http://127.0.0.1:!ENGINE_PORT! ^(owned by the Tauri app^)
echo   UI     : http://localhost:%UI_PORT% ^(embedded, not for a browser tab^)
echo   Stop   : run stop.bat
echo ===============================================
echo.
popd
endlocal
exit /b 0

:fail
echo.
echo MJ did not start.
echo.
popd
endlocal
pause
exit /b 1

REM ------------------------------------------------------------
REM  Helper: set PORT_BUSY=1 when a process is LISTENING on %1
REM ------------------------------------------------------------
:is_port_busy
set "PORT_BUSY=0"
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /c:"LISTENING" ^| findstr /c:":%~1 "') do (
    set "PORT_BUSY=1"
)
exit /b 0
