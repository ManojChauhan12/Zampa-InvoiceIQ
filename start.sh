
#!/usr/bin/env bash

set -e

cd "$(dirname "$0")"

export BACKEND_URL="http://127.0.0.1:8000"

echo "Starting FastAPI backend..."

python3 -m uvicorn backend.main:app \
    --host 127.0.0.1 \
    --port 8000 &

BACKEND_PID=$!

trap 'kill "$BACKEND_PID" 2>/dev/null || true' EXIT

sleep 5

if ! kill -0 "$BACKEND_PID" 2>/dev/null; then
    echo "Backend failed to start."
    exit 1
fi

echo "Starting Streamlit frontend..."

python3 -m streamlit run app.py \
    --server.address 0.0.0.0 \
    --server.port "${PORT:-8501}" \
    --server.headless true
