# Isolated builder for the M920 runner; never copy private artwork into layers.
FROM python:3.12-slim-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git nodejs build-essential \
    && rm -rf /var/lib/apt/lists/*
