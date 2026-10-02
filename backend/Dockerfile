FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    curl \
    libpq-dev \
    gcc \
    poppler-utils \
    fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

# Install dependencies via pip
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy source code and migration assets
COPY src ./src
COPY alembic ./alembic
COPY alembic.ini ./

# Entrypoint (bootstrap empty DB + alembic upgrade head before CMD)
COPY entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

# Expose port
EXPOSE 8000

# Run the application
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
