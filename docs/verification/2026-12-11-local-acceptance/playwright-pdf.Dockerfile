FROM mcr.microsoft.com/playwright:v1.63.0-noble
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils poppler-data fonts-noto-cjk && rm -rf /var/lib/apt/lists/*
