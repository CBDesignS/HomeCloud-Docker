FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends openssl && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backups.py browse.py bootstrap.py devices.py app.py start.sh ./
COPY templates/ templates/
COPY static/ static/
# Source archives may have been extracted with umask 077.
RUN chmod 755 /app templates static && chmod 644 backups.py browse.py bootstrap.py devices.py app.py start.sh templates/*.html static/*.css static/*.js
USER 1000:1000
ENTRYPOINT ["sh","start.sh"]
