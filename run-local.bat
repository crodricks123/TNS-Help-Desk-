@echo off
setlocal
set AUTH_MODE=password
set SEED_DEMO=0
if not defined DATABASE_URL set DATABASE_URL=sqlite:///./issuedesk-fresh.db
if not defined SEED_LOCAL_TEST_ACCOUNTS set SEED_LOCAL_TEST_ACCOUNTS=0
set RUN_BACKGROUND_WORKERS=0
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Project virtual environment not found. Create it and install requirements.txt first.
  echo See README.md for setup instructions.
  exit /b 1
)
".venv\Scripts\python.exe" run_local.py
endlocal
