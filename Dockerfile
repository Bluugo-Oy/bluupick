# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 BEPCIS_DATA=/app/data BEPCIS_PORT=8000
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && groupadd -r bepcis && useradd -r -g bepcis -d /app -s /usr/sbin/nologin bepcis
COPY . .
RUN chmod +x entrypoint.sh && chown -R bepcis:bepcis /app
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s --start-period=90s --retries=3 \
  CMD python -c "import os,urllib.request;urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"BEPCIS_PORT\",\"8000\")}/login/',timeout=4)"
ENTRYPOINT ["./entrypoint.sh"]
