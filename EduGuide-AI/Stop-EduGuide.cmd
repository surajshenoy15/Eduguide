@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Stop EduGuide AI
if not exist "docker-compose.yml" (
    echo ERROR: Place this file next to docker-compose.yml in the EduGuide-AI project root.
    goto DONE
)
where docker >nul 2>&1
if errorlevel 1 (
    echo ERROR: Docker is unavailable.
    goto DONE
)
docker info >nul 2>&1
if errorlevel 1 (
    echo ERROR: Docker Desktop is not running.
    goto DONE
)
echo Stopping EduGuide AI without deleting volumes...
docker compose --profile research stop
if errorlevel 1 (
    echo ERROR: One or more services may still be running.
) else (
    echo Stopped. PostgreSQL and Ollama data volumes are preserved.
)
:DONE
echo.
pause
endlocal
