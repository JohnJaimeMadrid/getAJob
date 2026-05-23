FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY matching/  ./matching/
COPY backend/   ./backend/
COPY frontend/  ./frontend/
COPY workers/   ./workers/
COPY alembic/   ./alembic/
COPY alembic.ini .

EXPOSE 8080

CMD ["sh", "-c", "alembic upgrade head && uvicorn backend.main:app --host 0.0.0.0 --port 8080 --timeout-keep-alive 75"]
