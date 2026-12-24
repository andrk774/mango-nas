FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 NAS_HOME=/nas
WORKDIR /app
RUN --mount=type=bind,target=/src --mount=type=secret,id=build_ca \
    set -eu; \
    if [ -f /run/secrets/build_ca ]; then export PIP_CERT=/run/secrets/build_ca; fi; \
    pip install --no-cache-dir --disable-pip-version-check -r /src/requirements.txt; \
    pip check; \
    useradd --uid 11042 --create-home mango; \
    mkdir -p /nas/state /nas/files /nas/backups; \
    chown mango:mango /nas/*; chmod 700 /nas/*; \
    cp -r /src/*.py /src/index.html /src/public /src/licenses /src/requirements.txt /app; \
    chmod -R a+rX /app
USER mango
EXPOSE 8440
HEALTHCHECK --start-period=6s --interval=30s --timeout=5s CMD python -c "import urllib.request as r;r.urlopen('http://127.0.0.1:8440/health',timeout=3)"
CMD ["python","-m","uvicorn","main:app","--host","0.0.0.0","--port","8440","--no-access-log","--no-proxy-headers"]
