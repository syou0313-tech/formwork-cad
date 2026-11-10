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

# Install dependencies via pip. constraints.txt pins every package (including transitive ones)
# to the combination that was tested and released; without it each rebuild pulls newer versions.
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt

# The installed kombu must accept the installed redis-py. `pip check` does not see this
# (kombu declares its redis requirement only as an extra): on 2026-11-10 a rebuild pulled
# kombu 5.7.0, which rejects redis-py 5.0.1, and the worker could not start.
RUN python -c "from kombu.transport.redis import Channel; Channel._get_client(Channel.__new__(Channel))"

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
