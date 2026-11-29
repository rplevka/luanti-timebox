FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TIMEBOX_DB_PATH=/data/timebox.db

WORKDIR /app
COPY pyproject.toml README.md /app/
COPY src /app/src
RUN pip install --no-cache-dir .

EXPOSE 8088
CMD ["uvicorn", "timeboxd.main:app", "--host", "0.0.0.0", "--port", "8088"]
