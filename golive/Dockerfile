FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    XDB_HOME=/var/lib/xdb XDB_HOST=0.0.0.0 XDB_ENV=production XDB_ALLOW_REGISTER=false
WORKDIR /app
COPY requirements-server.txt .
RUN pip install --no-cache-dir -r requirements-server.txt
COPY xdb ./xdb
COPY static ./static
# Your starting data. It is copied into the volume ONLY the first time the container starts.
COPY state /seed
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-entrypoint.sh && mkdir -p /var/lib/xdb
VOLUME /var/lib/xdb
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/health')" || exit 1
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["python", "-m", "xdb.server"]
