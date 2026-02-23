#!/bin/bash

# Contexto Development Startup Script
# Runs all services needed for local development

set -e

echo "🚀 Starting Contexto Development Environment..."

# Start infrastructure (Postgres + Qdrant)
echo "📦 Starting infrastructure services..."
docker-compose -f docker-compose.dev.yml up -d

# Wait for services to be ready
echo "⏳ Waiting for services to be ready..."
sleep 3

# Check if Qdrant is ready
until curl -s http://localhost:6333/healthz > /dev/null 2>&1; do
    echo "   Waiting for Qdrant..."
    sleep 1
done
echo "✅ Qdrant is ready"

# Check if Postgres is ready
until docker-compose -f docker-compose.dev.yml exec -T postgres pg_isready -U contexto > /dev/null 2>&1; do
    echo "   Waiting for Postgres..."
    sleep 1
done
echo "✅ Postgres is ready"

# Start backend in background
echo "🐍 Starting Backend (FastAPI)..."
cd backend
if [ ! -d ".venv" ]; then
    echo "   Creating virtual environment..."
    python3 -m venv .venv
    source .venv/bin/activate
    pip install -e ".[dev]"
else
    source .venv/bin/activate
fi

# Run migrations if alembic is configured
if [ -f "alembic.ini" ]; then
    echo "📊 Running database migrations..."
    alembic upgrade head 2>/dev/null || echo "   (migrations skipped)"
fi

uvicorn app.main:app --reload --port 8000 &
BACKEND_PID=$!
cd ..

# Start frontend in background
echo "⚛️  Starting Frontend (Next.js)..."
cd frontend
if [ ! -d "node_modules" ]; then
    echo "   Installing dependencies..."
    npm install
fi
npm run dev &
FRONTEND_PID=$!
cd ..

echo ""
echo "✨ Contexto is running!"
echo "   Frontend: http://localhost:3000"
echo "   Backend:  http://localhost:8000"
echo "   API Docs: http://localhost:8000/docs"
echo ""
echo "Press Ctrl+C to stop all services"

# Trap Ctrl+C to cleanup
cleanup() {
    echo ""
    echo "🛑 Stopping services..."
    kill $BACKEND_PID 2>/dev/null || true
    kill $FRONTEND_PID 2>/dev/null || true
    docker-compose -f docker-compose.dev.yml down
    echo "👋 Goodbye!"
    exit 0
}

trap cleanup SIGINT SIGTERM

# Wait for processes
wait
