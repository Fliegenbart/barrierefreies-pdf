# Integration in voxdrop

Diese Anleitung beschreibt, wie der PDF/UA-Service in das bestehende voxdrop-Projekt integriert wird.

## Voraussetzungen

- voxdrop-Projekt (https://github.com/Fliegenbart/voxdrop)
- Server mit NVIDIA GPU (min. 8GB VRAM, empfohlen: 16GB)
- Docker mit NVIDIA Container Toolkit
- Node.js 18+

## Schnellstart

### 1. Repository klonen

```bash
cd /pfad/zu/voxdrop
git clone https://github.com/Fliegenbart/barrierefreies-pdf.git pdfua-service
```

### 2. Docker Compose erweitern

Kopiere `docker-compose.pdfua.yml` ins voxdrop-Hauptverzeichnis:

```bash
cp pdfua-service/integration/voxdrop/docker-compose.pdfua.yml .
```

Starte mit beiden Compose-Files:

```bash
docker-compose -f docker-compose.yml -f docker-compose.pdfua.yml up -d
```

### 3. Backend-Routes hinzufügen

In `server/routes.ts`:

```typescript
import { registerPptxRoutes } from "./pptx-routes";

// In der setupRoutes Funktion:
registerPptxRoutes(app);
```

Kopiere die Route-Datei:

```bash
cp pdfua-service/integration/voxdrop/pptx-routes.ts server/
```

Installiere zusätzliche Dependencies:

```bash
npm install form-data node-fetch@2
```

### 4. Frontend-Komponente aktualisieren

Ersetze die bestehende PPTX-Komponente in `client/src/pages/tools.tsx` mit dem Code aus `tools-pptx-component.tsx`.

## Architektur

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│   voxdrop UI    │────▶│  voxdrop Server │────▶│  pdfua-service  │
│   (React)       │     │  (Express)      │     │  (FastAPI+GPU)  │
└─────────────────┘     └─────────────────┘     └────────┬────────┘
                                                         │
                                                         ▼
                                                ┌─────────────────┐
                                                │   pdfua-java    │
                                                │ (OpenHTMLtoPDF) │
                                                └─────────────────┘
```

## API-Endpunkte

| Endpunkt | Methode | Beschreibung |
|----------|---------|--------------|
| `/api/convert-pptx` | POST | PPTX hochladen, Job starten |
| `/api/convert-pptx/jobs/:id` | GET | Job-Status abfragen |
| `/api/convert-pptx/jobs/:id/download` | GET | PDF herunterladen |
| `/api/convert-pptx/jobs/:id/report` | GET | Validierungsbericht |
| `/api/convert-pptx/health` | GET | Service-Health-Check |

## Umgebungsvariablen

| Variable | Standard | Beschreibung |
|----------|----------|--------------|
| `PDFUA_SERVICE_URL` | `http://pdfua-service:8000` | URL des PDF/UA-Service |

## GPU-Anforderungen

Der Service nutzt die GPU exklusiv für das Vision-Language-Model (Qwen2.5-VL 7B):

- **Minimum**: NVIDIA GPU mit 8GB VRAM (RTX 3070 oder besser)
- **Empfohlen**: 16GB VRAM für größere Präsentationen
- **OCR**: Läuft auf CPU (PaddleOCR)

## Erster Start

Beim ersten Start werden die Model-Weights heruntergeladen (~15GB). Dies dauert je nach Verbindung 10-30 Minuten.

```bash
# Logs beobachten
docker-compose logs -f pdfua-service

# Health-Check
curl http://localhost:8001/health
```

## Troubleshooting

### GPU nicht erkannt

```bash
# NVIDIA Container Toolkit prüfen
nvidia-smi
docker run --rm --gpus all nvidia/cuda:12.0-base-ubuntu22.04 nvidia-smi
```

### Out of Memory

Reduziere die Quantisierung in `docker-compose.pdfua.yml`:

```yaml
environment:
  - VD_QUANTIZATION=int4  # statt nf4
```

### Service nicht erreichbar

```bash
# Netzwerk prüfen
docker network ls
docker network inspect voxdrop-network

# Container-Status
docker-compose ps
```

## Lokales Testen (ohne GPU)

Für Entwicklung ohne GPU kann der Demo-Server verwendet werden:

```bash
cd pdfua-service
python demo_server.py
```

Dies simuliert die Konvertierung ohne echte PDF/UA-Generierung.
