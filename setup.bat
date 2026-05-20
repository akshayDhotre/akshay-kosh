@echo off
REM Akshay Kosh setup for Windows (no make required)
REM Run this from PowerShell or Command Prompt:  .\setup.bat

echo Setting up Akshay Kosh...

REM Install Python dependencies
where uv >nul 2>&1
if %errorlevel% == 0 (
    echo Using uv...
    uv sync
) else (
    echo Using pip...
    pip install -r requirements.txt
)

REM Create required directories
if not exist raw mkdir raw
if not exist wiki mkdir wiki

REM Copy .env if it doesn't exist
if not exist .env (
    copy .env.example .env
    echo.
    echo Created .env - open it and add your API key.
) else (
    echo .env already exists - skipping.
)

echo.
echo Setup complete. Next steps:
echo   1. Edit .env and set your OPENAI_API_KEY (or switch provider)
echo   2. Install Ollama from https://ollama.com/download
echo   3. Run:  ollama pull qwen2.5:7b
echo   4. Copy example files from examples\raw to raw, then run:  python -m src.compiler compile
echo   5. Start the server:  uvicorn src.server:app --reload --port 8000
echo.
echo For the web UI, also run in a second terminal:
echo   cd web ^&^& npm install ^&^& npm run dev
echo   Then open http://localhost:5173
