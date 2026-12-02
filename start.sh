
#!/usr/bin/env bash

set -e

# Activate virtual environment if available
if [ -f "venv/bin/activate" ]; then
    source venv/bin/activate
fi

export BACKEND_URL="http://127.0.0.1:8000"

# Start FastAPI backend
echo "Starting FastAPI backend..."

python3 -m uvicorn backend.main:app \
    --host 127.0.0.1 \
    --port 8000 &

BACKEND_PID=$!

# Stop backend when application closes
trap 'kill "$BACKEND_PID" 2>/dev/null || true' EXIT

sleep 3

# Start Streamlit frontend
echo "Starting Streamlit frontend..."

python3 -m streamlit run app.py \
    --server.address 0.0.0.0 \
    --server.port "${PORT:-8501}" \
    --server.headless true
