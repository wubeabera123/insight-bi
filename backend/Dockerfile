FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# A font with Ge'ez letters, so Amharic text in PDF exports isn't printed as boxes (about 1 MB).
RUN apt-get update     && apt-get install -y --no-install-recommends fonts-sil-abyssinica     && rm -rf /var/lib/apt/lists/*

# INSTALL_DEV=true adds test tools (pytest); production images skip them.
ARG INSTALL_DEV=false
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && if [ "$INSTALL_DEV" = "true" ]; then pip install --no-cache-dir -r requirements-dev.txt; fi

COPY . .

CMD ["sh", "start.sh"]
