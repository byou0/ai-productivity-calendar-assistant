FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 APP_ENV=production
WORKDIR /app
COPY backend/requirements.production.txt /app/backend/requirements.production.txt
RUN pip install --no-cache-dir -r backend/requirements.production.txt
COPY backend /app/backend
RUN useradd --create-home --uid 10001 dehaze
USER dehaze
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn backend.railway_app:app --host 0.0.0.0 --port ${PORT:-8000} --timeout-graceful-shutdown 30"]
