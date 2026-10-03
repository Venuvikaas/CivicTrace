FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY civictrace ./civictrace
COPY apps ./apps
COPY packages ./packages
COPY migrations ./migrations
COPY scripts ./scripts
RUN pip install --no-cache-dir -e ".[dev]"
# Non-root runtime: the API needs no root privileges (uvicorn binds the
# unprivileged port 8000; state lives in postgres/object storage, never in
# the image). runtime files stay root-owned read-only; the app user owns
# /app (working tree incl. ./var store default) and its home directory.
RUN useradd --create-home --shell /usr/sbin/nologin appuser \
 && mkdir -p /app/var/store \
 && chown -R appuser:appuser /app /home/appuser
EXPOSE 8000
USER appuser
CMD ["uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
