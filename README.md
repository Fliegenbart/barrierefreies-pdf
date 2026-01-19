# voxdrop-pptx2pdfua

Convert PowerPoint presentations (PPTX) to accessible PDF/UA with high quality.

## Features

- **100% Local Processing**: No external APIs, GDPR/DSGVO compliant
- **GPU-Accelerated VLM**: Qwen2.5-VL 7B for semantic understanding
- **Async Pipeline**: Parallel OCR, streaming rendering
- **PDF/UA Compliance**: veraPDF validation with repair loop
- **Evidence-First**: All content traced to sources
- **Secure**: tmpfs storage, safe logging, tenant isolation

## Architecture

```
PPTX → [Parse + Render] → [OCR] → [Layout Analysis] → [VLM Semantics]
                                           ↓
    [PDF/UA] ← [HTML Render] ← [QA/Repair] ← [Optimizer]
        ↓
   [veraPDF] → [Repair Loop] → output.pdf
```

## Requirements

- Docker with NVIDIA runtime
- NVIDIA GPU with 20GB+ VRAM (RTX 4000 SFF Ada or better)
- 32GB+ RAM recommended

## Quick Start

### 1. Build and Start Services

```bash
# Clone repository
cd voxdrop-pptx2pdfua

# Build and start
docker-compose up -d --build

# Check status
docker-compose ps
docker-compose logs -f python
```

### 2. Convert a Presentation

**Via API:**
```bash
# Upload and convert
curl -X POST "http://localhost:8000/convert" \
  -F "file=@presentation.pptx" \
  | jq .

# Check status
curl "http://localhost:8000/jobs/{job_id}"

# Download result
curl -o output.pdf "http://localhost:8000/jobs/{job_id}/download"
```

**Via CLI (inside container):**
```bash
docker-compose exec python python -m app.cli convert /path/to/presentation.pptx -o output.pdf
```

### 3. Validate Existing PDF

```bash
docker-compose exec python python -m app.cli validate /path/to/document.pdf
```

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/convert` | POST | Upload PPTX for conversion |
| `/jobs/{id}` | GET | Get job status |
| `/jobs/{id}/download` | GET | Download converted PDF |
| `/jobs/{id}/report` | GET | Get processing report |
| `/jobs` | GET | List all jobs |
| `/health` | GET | Service health check |

## Configuration

Environment variables (set in docker-compose.yml):

| Variable | Default | Description |
|----------|---------|-------------|
| `VD_DEBUG` | false | Enable debug mode |
| `VD_LOG_LEVEL` | INFO | Log level |
| `VD_SAFE_LOGGING` | true | GDPR-safe logging |
| `VD_GPU_DEVICE` | cuda:0 | GPU device |
| `VD_VLM_MODEL` | Qwen/Qwen2.5-VL-7B-Instruct | VLM model |
| `VD_QUANTIZATION` | nf4 | Model quantization |
| `VD_OCR_ENGINE` | paddleocr | OCR engine |
| `VD_OCR_WORKERS` | 4 | Parallel OCR workers |
| `VD_PDFUA_URL` | http://java-pdfua:8080 | PDF/UA service URL |
| `VD_PDFUA_LANG` | de | Default language |

## Pipeline Stages

### Stage A: Evidence Extraction
- Deep PPTX parsing (shapes, z-order, fonts, tables, charts)
- LibreOffice PDF rendering (warm listener)
- Streaming PNG generation

### Stage B: OCR (CPU)
- PaddleOCR (primary) or Tesseract (fallback)
- Starts immediately as each slide PNG is ready
- CPU-only to reserve GPU for VLM

### Stage C: Layout Analysis
- Reading order heuristics
- Column detection
- Z-order fusion for complex layouts

### Stage D: VLM Semantics (GPU)
- Chain-of-density prompting
- Observation pass + Structured JSON pass
- Evidence-referenced output

### Stage E: Optimization
- Table continuation detection and merge
- Decorative element handling
- Reading order validation

### Stage F: PDF/UA Generation
- Semantic HTML rendering
- OpenHTMLtoPDF for PDF/UA
- veraPDF validation
- Repair loop (max 2 iterations)

## Output Files

| File | Description |
|------|-------------|
| `output.pdf` | Final PDF/UA document |
| `accessible.html` | Semantic HTML version |
| `report.json` | Processing report (JSON) |
| `report.html` | Processing report (HTML) |
| `manifest.json` | Job metadata |

## Integration mit voxdrop

Dieser Service kann in das bestehende voxdrop-Projekt integriert werden, um die "PPTX to PDF" Funktion zu aktivieren.

### Schnellintegration

```bash
# Im voxdrop-Projektverzeichnis:
git clone https://github.com/Fliegenbart/barrierefreies-pdf.git pdfua-service
bash pdfua-service/integration/voxdrop/setup.sh
```

Detaillierte Anleitung: [integration/voxdrop/README.md](integration/voxdrop/README.md)

### Enthaltene Integrationsdateien

| Datei | Beschreibung |
|-------|--------------|
| `docker-compose.pdfua.yml` | Docker Compose Overlay |
| `pptx-routes.ts` | Express.js Backend-Routes |
| `tools-pptx-component.tsx` | React Frontend-Komponente |
| `setup.sh` | Automatisches Setup-Skript |

## Development

### Run Tests
```bash
docker-compose exec python pytest
```

### Local Development
```bash
cd services/python
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python -m app.cli info
```

### Build Java Service Separately
```bash
cd services/java
./mvnw package
java -jar target/pdfua-service-1.0.0.jar
```

## Troubleshooting

### GPU Not Detected
```bash
# Check NVIDIA runtime
docker run --rm --gpus all nvidia/cuda:12.1-base-ubuntu22.04 nvidia-smi
```

### VLM Out of Memory
- Ensure 20GB+ VRAM available
- Check quantization is set to `nf4`
- Reduce `VD_OCR_WORKERS` if needed

### LibreOffice Timeout
- Increase `VD_LO_TIMEOUT` environment variable
- Check LibreOffice listener status in logs

### veraPDF Failures
- Check report.html for specific errors
- Repair loop handles most common issues
- Some complex layouts may require manual review

## License

Proprietary - All rights reserved.

## Support

For issues and questions, contact the development team.
