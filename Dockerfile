# ARKS Docker Configuration
# Multi-stage build for production

FROM python:3.10-slim as base

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1

# Install system dependencies for ML libraries
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ============================================
# Builder stage - install dependencies
# ============================================
FROM base as builder

# Install Python build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    python3-dev \
    pkg-config \
    && rm -rf /var/lib/apt/lists/*

# Create virtual environment
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install dependencies with compiled extensions
COPY pyproject.toml ./
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir --compile .

# ============================================
# Production stage
# ============================================
FROM base as production

# Copy virtual environment from builder
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install runtime dependencies (non-compiled)
RUN apt-get update && apt-get install -y --no-install-recommends \
    # For sentence-transformers / onnxruntime
    libgomp1 \
    # For PDF processing
    libffi-dev \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user for security
RUN groupadd --gid 1000 arks && \
    useradd --uid 1000 --gid arks --shell /bin/bash --create-home arks

# Copy application code
COPY --chown=arks:arks . .

# Create necessary directories with correct permissions
RUN mkdir -p /app/data /app/logs && chown -R arks:arks /app

USER arks

# Default port (Streamlit default)
EXPOSE 8501

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8501/_stcore/health || exit 1

# Default command - run Streamlit UI
CMD ["streamlit", "run", "app/main.py", "--server.address", "0.0.0.0", "--server.port", "8501"]

# ============================================
# Development stage
# ============================================
FROM base as development

# Copy virtual environment from builder
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install development dependencies
COPY pyproject.toml ./
RUN pip install --no-cache-dir --compile ".[dev]"

# Create dev user
RUN groupadd --gid 1000 arks && \
    useradd --uid 1000 --gid arks --shell /bin/bash --create-home arks

# Copy application
COPY --chown=arks:arks . .

# Create directories
RUN mkdir -p /app/data /app/logs && chown -R arks:arks /app

USER arks

WORKDIR /app

EXPOSE 8501

# Development command with hot reload
CMD ["streamlit", "run", "app/main.py", "--server.address", "0.0.0.0", "--server.port", "8501", "--server.headless", "false"]

# ============================================
# API-only stage (for FastAPI)
# ============================================
FROM production as api

# Override command for API-only mode
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
EXPOSE 8000
