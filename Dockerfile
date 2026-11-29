FROM python:3.13-slim-trixie

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    AE_REGION=DE \
    AE_CURRENCY=EUR \
    AE_LOCALE=de_DE \
    AE_CHROME_BINARY=/usr/bin/chromium

WORKDIR /app

# Use Debian's packaged browser, including its sandbox support.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates chromium chromium-sandbox \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY aliexpress_mcp ./aliexpress_mcp
RUN pip install .

RUN useradd --system --uid 10001 --create-home --shell /usr/sbin/nologin mcp
ENV HOME=/home/mcp
USER mcp

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=45s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=5).status == 200 else 1)"

CMD ["aliexpress-mcp"]
