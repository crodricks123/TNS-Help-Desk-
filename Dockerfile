FROM python:3.12-slim

WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8000

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app app
RUN addgroup --system app && adduser --system --ingroup app app
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=4s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:' + __import__('os').getenv('PORT', '8000') + '/api/health', timeout=3)"]
CMD ["sh", "-c", "gunicorn -k uvicorn.workers.UvicornWorker -w 2 --timeout 60 --graceful-timeout 30 --error-logfile - -b 0.0.0.0:${PORT} app.main:app"]
