/**
 * Updated PPTX to PDF component for voxdrop tools.tsx
 *
 * Replace the existing PptxToPdf component in client/src/pages/tools.tsx
 * with this updated version that connects to the pdfua-service.
 */

import { useState, useCallback } from "react";
import { useDropzone } from "react-dropzone";

interface JobProgress {
  phase: string;
  percentage: number;
  total_slides?: number;
  processed_slides?: number;
  current_slide?: number;
}

interface JobStatus {
  id: string;
  status: "pending" | "running" | "completed" | "failed";
  progress: JobProgress;
  result?: {
    success: boolean;
    pdfua_compliant: boolean;
    processing_time_seconds: number;
  };
}

const PHASE_LABELS: Record<string, string> = {
  init: "Initialisierung...",
  parsing: "PPTX wird analysiert...",
  rendering: "Folien werden gerendert...",
  ocr: "Texterkennung (OCR)...",
  vlm: "KI-Analyse (Alternativtexte)...",
  building: "HTML wird generiert...",
  pdfua: "PDF/UA wird erstellt...",
  validate: "Barrierefreiheit wird geprüft...",
  repair: "Fehler werden behoben...",
  completed: "Fertig!"
};

export function PptxToPdfConverter() {
  const [file, setFile] = useState<File | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [status, setStatus] = useState<JobStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isConverting, setIsConverting] = useState(false);

  const onDrop = useCallback((acceptedFiles: File[]) => {
    const pptxFile = acceptedFiles.find(f =>
      f.name.toLowerCase().endsWith(".pptx")
    );
    if (pptxFile) {
      setFile(pptxFile);
      setError(null);
      setStatus(null);
      setJobId(null);
    } else {
      setError("Bitte eine PPTX-Datei hochladen");
    }
  }, []);

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: {
      "application/vnd.openxmlformats-officedocument.presentationml.presentation": [".pptx"]
    },
    maxFiles: 1,
    maxSize: 100 * 1024 * 1024 // 100MB
  });

  const pollJobStatus = async (id: string) => {
    try {
      const response = await fetch(`/api/convert-pptx/jobs/${id}`);
      if (!response.ok) throw new Error("Status konnte nicht abgerufen werden");

      const jobStatus: JobStatus = await response.json();
      setStatus(jobStatus);

      if (jobStatus.status === "running" || jobStatus.status === "pending") {
        setTimeout(() => pollJobStatus(id), 1000);
      } else if (jobStatus.status === "completed") {
        setIsConverting(false);
      } else if (jobStatus.status === "failed") {
        setIsConverting(false);
        setError("Konvertierung fehlgeschlagen");
      }
    } catch (err) {
      setError("Verbindung zum Server verloren");
      setIsConverting(false);
    }
  };

  const handleConvert = async () => {
    if (!file) return;

    setIsConverting(true);
    setError(null);
    setStatus(null);

    try {
      const formData = new FormData();
      formData.append("file", file);

      const response = await fetch("/api/convert-pptx", {
        method: "POST",
        body: formData
      });

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.error || "Upload fehlgeschlagen");
      }

      const result = await response.json();
      setJobId(result.job_id);

      // Start polling
      pollJobStatus(result.job_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unbekannter Fehler");
      setIsConverting(false);
    }
  };

  const handleDownload = async () => {
    if (!jobId) return;

    try {
      const response = await fetch(`/api/convert-pptx/jobs/${jobId}/download`);
      if (!response.ok) throw new Error("Download fehlgeschlagen");

      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = file?.name.replace(".pptx", "_barrierefrei.pdf") || "accessible.pdf";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (err) {
      setError("Download fehlgeschlagen");
    }
  };

  const handleViewReport = async () => {
    if (!jobId) return;
    window.open(`/api/convert-pptx/jobs/${jobId}/report?format=html`, "_blank");
  };

  const resetForm = () => {
    setFile(null);
    setJobId(null);
    setStatus(null);
    setError(null);
    setIsConverting(false);
  };

  return (
    <div className="pptx-converter">
      <h2>PPTX zu barrierefreiem PDF</h2>
      <p className="description">
        Konvertiert PowerPoint-Dateien in PDF/UA-konforme, barrierefreie PDFs.
        Die KI generiert automatisch Alternativtexte für Bilder.
      </p>

      {/* Dropzone */}
      {!isConverting && !status?.result && (
        <div
          {...getRootProps()}
          className={`dropzone ${isDragActive ? "active" : ""} ${file ? "has-file" : ""}`}
        >
          <input {...getInputProps()} />
          {file ? (
            <div className="file-info">
              <span className="file-icon">📄</span>
              <span className="file-name">{file.name}</span>
              <span className="file-size">
                ({(file.size / 1024 / 1024).toFixed(2)} MB)
              </span>
            </div>
          ) : isDragActive ? (
            <p>Datei hier ablegen...</p>
          ) : (
            <p>PPTX-Datei hierher ziehen oder klicken zum Auswählen</p>
          )}
        </div>
      )}

      {/* Error */}
      {error && (
        <div className="error-message">
          <span>⚠️</span> {error}
        </div>
      )}

      {/* Progress */}
      {status && status.status !== "completed" && (
        <div className="progress-container">
          <div className="progress-bar">
            <div
              className="progress-fill"
              style={{ width: `${status.progress.percentage}%` }}
            />
          </div>
          <div className="progress-info">
            <span className="phase">
              {PHASE_LABELS[status.progress.phase] || status.progress.phase}
            </span>
            <span className="percentage">{status.progress.percentage}%</span>
          </div>
          {status.progress.total_slides && (
            <div className="slide-info">
              Folie {status.progress.current_slide || 0} von {status.progress.total_slides}
            </div>
          )}
        </div>
      )}

      {/* Result */}
      {status?.status === "completed" && status.result && (
        <div className="result-container">
          <div className={`result-badge ${status.result.pdfua_compliant ? "success" : "warning"}`}>
            {status.result.pdfua_compliant ? "✓ PDF/UA konform" : "⚠ Teilweise konform"}
          </div>
          <div className="result-info">
            Verarbeitung in {status.result.processing_time_seconds.toFixed(1)} Sekunden
          </div>
          <div className="result-actions">
            <button onClick={handleDownload} className="btn-primary">
              📥 PDF herunterladen
            </button>
            <button onClick={handleViewReport} className="btn-secondary">
              📋 Bericht anzeigen
            </button>
            <button onClick={resetForm} className="btn-tertiary">
              🔄 Neue Datei
            </button>
          </div>
        </div>
      )}

      {/* Convert Button */}
      {file && !isConverting && !status?.result && (
        <button onClick={handleConvert} className="btn-convert">
          Konvertieren starten
        </button>
      )}

      {/* Info */}
      <div className="info-section">
        <h4>Funktionen:</h4>
        <ul>
          <li>Automatische Alternativtext-Generierung durch KI (Qwen2.5-VL)</li>
          <li>PDF/UA-Konformität nach ISO 14289-1</li>
          <li>Strukturierte Tags für Screenreader</li>
          <li>Barrierefreie Tabellen und Listen</li>
          <li>DSGVO-konforme lokale Verarbeitung</li>
        </ul>
      </div>
    </div>
  );
}
