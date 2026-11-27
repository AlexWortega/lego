FROM python:3.11-slim AS raster
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev && rm -rf /var/lib/apt/lists/*
COPY brickwork/preview_raster.c /tmp/preview_raster.c
RUN cc -O3 -shared -fPIC /tmp/preview_raster.c -o /tmp/preview_raster.so -lm

FROM python:3.11-slim
WORKDIR /opt/lego
COPY wheels /wheels
RUN pip install --no-index --find-links=/wheels bricklayer-sdk scipy pillow zstandard && rm -rf /wheels
COPY codex codex-code-mode-host rg /usr/local/bin/
COPY lego.py lego ./
COPY brickwork ./brickwork
COPY --from=raster /tmp/preview_raster.so ./brickwork/
COPY solver-guide.md /work/AGENTS.md
COPY catalog.sqlite ./data/catalog.sqlite
COPY guest.py /opt/guest.py
RUN ln -s /usr/local/bin/codex /usr/local/bin/apply_patch && mkdir -p /work /home/builder && useradd -d /home/builder builder && chown builder /work /home/builder && chmod +x /usr/local/bin/codex /usr/local/bin/rg /usr/local/bin/codex-code-mode-host && printf '#!/bin/sh\nexec python /opt/lego/lego.py "$@"\n' >/opt/lego/lego && chmod +x /opt/lego/lego && ln -s /opt/lego/lego /work/lego
ENV PYTHONPATH=/opt/lego LEGO_FAST_PREVIEW=1 HOME=/home/builder CODEX_HOME=/home/builder/.codex RAYON_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
USER builder
WORKDIR /work
ENTRYPOINT ["python","-u","/opt/guest.py"]
