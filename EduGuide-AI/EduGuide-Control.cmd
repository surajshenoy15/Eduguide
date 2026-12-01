@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title EduGuide AI - Docker Control Panel

if not exist "docker-compose.yml" (
    echo.
    echo ERROR: docker-compose.yml not found.
    echo Copy this CMD file into your EduGuide-AI project root,
    echo alongside docker-compose.yml and .env.
    echo.
    pause
    exit /b 1
)

:MENU
cls
echo ==================================================
echo            EDUGUIDE AI - CONTROL PANEL
echo ==================================================
echo Project folder: %CD%
echo.
echo [1] START everything (website, admin, API, AI, workers)
echo [2] STOP everything (keeps your database and models)
echo [3] REBUILD / RESTART everything (apply code and .env)
echo [4] SHOW container status
echo [5] OPEN website, admin dashboard and API docs
echo [6] SHOW recent service logs
echo [7] EXIT
echo.
choice /C 1234567 /N /M "Select an option [1-7]: "
if errorlevel 7 goto END
if errorlevel 6 goto LOGS
if errorlevel 5 goto OPEN
if errorlevel 4 goto STATUS
if errorlevel 3 goto REBUILD
if errorlevel 2 goto STOP
if errorlevel 1 goto START

:CHECK
where docker >nul 2>&1
if errorlevel 1 (
    echo ERROR: Docker CLI is not installed or not on PATH.
    exit /b 1
)
docker info >nul 2>&1
if errorlevel 1 (
    echo ERROR: Docker engine is not running. Start Docker Desktop and try again.
    exit /b 1
)
docker compose version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Docker Compose is unavailable.
    exit /b 1
)
if not exist ".env" (
    echo ERROR: .env not found. Configure .env first.
    exit /b 1
)
docker compose --profile research config -q
if errorlevel 1 (
    echo ERROR: Docker Compose configuration is invalid.
    exit /b 1
)
exit /b 0

:START
cls
echo Starting EduGuide AI, including research workers and Ollama...
call :CHECK
if errorlevel 1 goto DONE
docker compose --profile research up -d --build
if errorlevel 1 (
    echo.
    echo ERROR: One or more services could not start. See logs below.
    docker compose --profile research ps -a
) else (
    echo.
    echo Start command completed. Verify all services are healthy:
    docker compose --profile research ps -a
    echo.
    echo Website:   http://localhost:5173
    echo Admin:     http://localhost:5173/admin/login
    echo FastAPI:   http://localhost:8002/docs
)
goto DONE

:STOP
cls
echo Stopping all EduGuide AI services safely...
call :CHECK
if errorlevel 1 goto DONE
docker compose --profile research stop
if errorlevel 1 (
    echo ERROR: Failed to stop one or more services.
) else (
    echo.
    echo All Compose services have been sent a stop request.
    echo PostgreSQL, Redis, uploads and Ollama model volumes are preserved.
)
goto DONE

:REBUILD
cls
echo Rebuilding and recreating EduGuide AI services...
echo This preserves named volumes, but temporarily restarts containers.
call :CHECK
if errorlevel 1 goto DONE
docker compose --profile research up -d --build --force-recreate
if errorlevel 1 (
    echo ERROR: Rebuild/restart encountered a problem.
) else (
    echo Rebuild/restart command completed.
)
docker compose --profile research ps -a
goto DONE

:STATUS
cls
call :CHECK
if errorlevel 1 goto DONE
docker compose --profile research ps -a
goto DONE

:OPEN
start "" "http://localhost:5173"
start "" "http://localhost:5173/admin/login"
start "" "http://localhost:8002/docs"
echo Opened EduGuide URLs in your default browser.
goto DONE

:LOGS
cls
call :CHECK
if errorlevel 1 goto DONE
docker compose --profile research logs --tail=50 api web worker beat ollama
goto DONE

:DONE
echo.
pause
goto MENU

:END
endlocal
exit /b 0
