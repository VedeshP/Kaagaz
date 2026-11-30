# One image for every Kaagaz Python service (govapi, mcp_server, agent) and the test suite.
# docker-compose.yml picks the command per service.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONIOENCODING=utf-8 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# libraqm: correct Devanagari shaping for SPECIMEN documents and PDFs (Pillow).
# ffmpeg: browser audio (WebM) -> 16 kHz WAV for speech-to-text.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libraqm0 ffmpeg curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements-dev.txt ./
# INSTALL_DEV=1 adds pyarrow (only needed to rebuild the LGD slice) for the `tools` service.
ARG INSTALL_DEV=0
RUN pip install -r requirements.txt \
    && if [ "$INSTALL_DEV" = "1" ]; then pip install -r requirements-dev.txt; fi

COPY . .
RUN python -c "from PIL import features; assert features.check('raqm'), 'libraqm missing: Hindi would render broken'" \
    && mkdir -p /app/var data/uploads data/output data/sessions data/cache/extract data/cache/tts data/cache/pincode

RUN useradd --create-home --uid 1000 kaagaz && chown -R kaagaz /app
USER kaagaz

EXPOSE 8080 8010 8011 8012
# Default: everything in one process (hosting). docker-compose.yml sets a command per service instead.
CMD ["python", "serve.py"]
