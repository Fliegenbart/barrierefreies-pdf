# Python service Dockerfile
FROM nvidia/cuda:12.1-runtime-ubuntu22.04

# Environment
ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3.11 \
    python3.11-venv \
    python3-pip \
    # LibreOffice for PPTX rendering
    libreoffice \
    libreoffice-writer \
    libreoffice-impress \
    unoconv \
    # Poppler for PDF to PNG
    poppler-utils \
    # Tesseract OCR (fallback)
    tesseract-ocr \
    tesseract-ocr-deu \
    tesseract-ocr-eng \
    # veraPDF dependencies
    default-jre-headless \
    # Image processing
    imagemagick \
    libgl1-mesa-glx \
    libglib2.0-0 \
    # Build tools
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Install veraPDF
RUN mkdir -p /opt/verapdf && \
    cd /opt/verapdf && \
    curl -L -o verapdf.zip https://software.verapdf.org/releases/1.24/verapdf-greenfield-1.24.1-installer.zip && \
    unzip verapdf.zip && \
    rm verapdf.zip && \
    ./verapdf-greenfield-*/verapdf-install -console -installation_dir /opt/verapdf -non_interactive && \
    ln -s /opt/verapdf/verapdf /usr/local/bin/verapdf

# Create app directory
WORKDIR /app

# Create Python virtual environment
RUN python3.11 -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY src/ ./src/

# Create directories
RUN mkdir -p /data/jobs /data/outputs /models

# Environment variables
ENV VD_TMPFS_BASE=/dev/shm/voxdrop
ENV VD_JOB_BASE=/data/jobs
ENV VD_OUTPUT_BASE=/data/outputs
ENV VD_LO_HOST=127.0.0.1
ENV VD_LO_PORT=2002
ENV VD_PDFUA_URL=http://java-pdfua:8080

# Expose port
EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# Run
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
