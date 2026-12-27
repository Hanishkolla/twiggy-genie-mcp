FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8000 TWIGGY_DB=/data/twiggy.sqlite
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir /data && useradd --create-home twiggy && chown twiggy:twiggy /data
COPY --chown=twiggy:twiggy . .
USER twiggy
EXPOSE 8000
CMD ["sh","-c","uvicorn twiggy.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
