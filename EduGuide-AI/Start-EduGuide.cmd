@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Start EduGuide AI
if not exist "docker-compose.yml" (
    echo ERROR: Place this file next to docker-compose.yml in the EduGuide-AI project root.
    goto DONE
)
where docker >nul 2>&1
if errorlevel 1 (
    echo ERROR: Docker is not installed or not on PATH.
    goto DONE
)
docker info >nul 2>&1
if errorlevel 1 (
    echo ERROR: Start Docker Desktop first.
    goto DONE
)
if not exist ".env" (
    echo ERROR: .env is missing.
    goto DONE
)
docker compose --profile research config -q
if errorlevel 1 goto DONE
docker compose --profile research up -d --build
if errorlevel 1 (
    echo ERROR: Docker failed to start all services.
) else (
    echo.
    echo Website: http://localhost:5173
    echo Admin:   http://localhost:5173/admin/login
    echo API:     http://localhost:8002/docs
)
docker compose --profile research ps -a
:DONE
echo.
pause
endlocal
