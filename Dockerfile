FROM python:3.12-slim
LABEL org.opencontainers.image.version="0.2.19"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends openssl && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --upgrade pip==26.3.1 && python -m pip install --no-cache-dir -r requirements.txt
COPY discovery.py recycle.py backups.py browse.py bootstrap.py devices.py app.py start.sh ./
COPY templates/ templates/
COPY static/ static/
# Source archives may have been extracted with umask 077.
RUN chmod 755 /app templates static && chmod 644 discovery.py recycle.py backups.py browse.py bootstrap.py devices.py app.py start.sh templates/*.html static/*.css static/*.js
USER 1000:1000
ENTRYPOINT ["sh","start.sh"]
