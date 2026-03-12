@echo off
cd /d "%~dp0"

REM Use backend venv
set "PYEXE=%CD%\venv\Scripts\python.exe"

echo Using Python: %PYEXE%
echo Starting HMS system...

REM API Gateway
@REM start "API Gateway" cmd /k ""%PYEXE%" -m uvicorn api_gateway.main:app --port 8000"

REM Services
@REM start "Camera Service" cmd /k ""%PYEXE%" -m services.camera_service.camera_service"

REM Workers
start "Emotion Worker" cmd /k ""%PYEXE%" -m workers.emotion_worker.emotion_worker"
start "Gaze Worker" cmd /k ""%PYEXE%" -m workers.gaze_worker.gaze_worker"
start "Stress Worker" cmd /k ""%PYEXE%" -m workers.stress_worker.stress_worker"
start "Posture Worker" cmd /k ""%PYEXE%" -m workers.posture_worker.posture_worker"
start "Mouse Worker" cmd /k ""%PYEXE%" -m workers.mouse_worker.mouse_worker"
start "Voice Worker" cmd /k ""%PYEXE%" -m workers.voice_worker.voice_worker"
start "HR Worker" cmd /k ""%PYEXE%" -m workers.hr_worker.hr_worker"
start "EEG Worker" cmd /k ""%PYEXE%" -m workers.eeg_worker.eeg_worker"

echo All launch commands sent.
pause
