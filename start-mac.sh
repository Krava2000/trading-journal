#!/bin/bash
# Запуск Trading Journal на Mac
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"

# ── Python venv ────────────────────────────────────────────────────────────────
VENV="$ROOT/.venv"
if [ ! -d "$VENV" ]; then
  echo "Создаём виртуальное окружение Python..."
  python3 -m venv "$VENV"
fi
source "$VENV/bin/activate"

# Устанавливаем зависимости если нужно
if ! python -c "import fastapi" 2>/dev/null; then
  echo "Устанавливаем Python зависимости..."
  pip install -r "$ROOT/backend/requirements-mac.txt"
fi

# ── .env файлы (всегда копируем Mac версию) ───────────────────────────────────
cp "$ROOT/backend/.env.mac" "$ROOT/backend/.env"
cp "$ROOT/frontend/.env.local.mac" "$ROOT/frontend/.env.local"

# ── Frontend build ─────────────────────────────────────────────────────────────
cd "$ROOT/frontend"
if [ ! -d "$ROOT/frontend/node_modules" ]; then
  echo "Устанавливаем npm пакеты (~1 минута)..."
  npm install
fi

# Права на node_modules/.bin (файлы могли прийти с Windows без execute)
chmod -R +x "$ROOT/frontend/node_modules/.bin/" 2>/dev/null || true

if [ ! -d "$ROOT/frontend/.next" ]; then
  echo "Собираем фронтенд (~2 минуты)..."
  npm run build
fi

# ── Запуск ─────────────────────────────────────────────────────────────────────
echo ""
echo "Запускаем бэкенд..."
cd "$ROOT"
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 &
BACKEND_PID=$!

echo "Запускаем фронтенд..."
cd "$ROOT/frontend"
npm start &
FRONTEND_PID=$!

echo ""
echo "✓ Trading Journal запущен: http://localhost:3000"
echo "  Для остановки: Ctrl+C"
echo ""

trap "kill $BACKEND_PID $FRONTEND_PID 2>/dev/null; echo 'Остановлено.'" EXIT
wait
