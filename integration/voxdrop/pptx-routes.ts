/**
 * PPTX to PDF/UA routes for voxdrop integration
 *
 * Add this to your server/routes.ts file in the voxdrop project.
 * Make sure pdfua-service is running (see docker-compose.pdfua.yml)
 */

import { Express, Request, Response } from "express";
import multer from "multer";
import FormData from "form-data";
import fetch from "node-fetch";

// Configuration
const PDFUA_SERVICE_URL = process.env.PDFUA_SERVICE_URL || "http://pdfua-service:8000";
const upload = multer({
  storage: multer.memoryStorage(),
  limits: { fileSize: 100 * 1024 * 1024 } // 100MB max
});

interface JobStatus {
  id: string;
  status: string;
  progress: {
    phase: string;
    percentage: number;
    total_slides?: number;
    processed_slides?: number;
    current_slide?: number;
  };
  result?: {
    success: boolean;
    pdfua_compliant: boolean;
    processing_time_seconds: number;
  };
}

/**
 * Register PPTX to PDF/UA routes
 */
export function registerPptxRoutes(app: Express) {

  /**
   * POST /api/convert-pptx
   * Upload a PPTX file and start conversion to PDF/UA
   */
  app.post("/api/convert-pptx", upload.single("file"), async (req: Request, res: Response) => {
    try {
      if (!req.file) {
        return res.status(400).json({ error: "No file uploaded" });
      }

      if (!req.file.originalname.toLowerCase().endsWith(".pptx")) {
        return res.status(400).json({ error: "Only PPTX files are supported" });
      }

      // Forward to pdfua-service
      const formData = new FormData();
      formData.append("file", req.file.buffer, {
        filename: req.file.originalname,
        contentType: req.file.mimetype,
      });

      const response = await fetch(`${PDFUA_SERVICE_URL}/convert`, {
        method: "POST",
        body: formData,
        headers: formData.getHeaders(),
      });

      if (!response.ok) {
        const error = await response.text();
        console.error("pdfua-service error:", error);
        return res.status(response.status).json({ error: "Conversion service error" });
      }

      const result = await response.json();
      return res.json(result);

    } catch (error) {
      console.error("PPTX conversion error:", error);
      return res.status(500).json({ error: "Internal server error" });
    }
  });

  /**
   * GET /api/convert-pptx/jobs/:jobId
   * Get status of a conversion job
   */
  app.get("/api/convert-pptx/jobs/:jobId", async (req: Request, res: Response) => {
    try {
      const { jobId } = req.params;

      const response = await fetch(`${PDFUA_SERVICE_URL}/jobs/${jobId}`);

      if (!response.ok) {
        if (response.status === 404) {
          return res.status(404).json({ error: "Job not found" });
        }
        return res.status(response.status).json({ error: "Service error" });
      }

      const status: JobStatus = await response.json();
      return res.json(status);

    } catch (error) {
      console.error("Job status error:", error);
      return res.status(500).json({ error: "Internal server error" });
    }
  });

  /**
   * GET /api/convert-pptx/jobs/:jobId/download
   * Download the converted PDF/UA file
   */
  app.get("/api/convert-pptx/jobs/:jobId/download", async (req: Request, res: Response) => {
    try {
      const { jobId } = req.params;

      const response = await fetch(`${PDFUA_SERVICE_URL}/jobs/${jobId}/download`);

      if (!response.ok) {
        if (response.status === 404) {
          return res.status(404).json({ error: "File not found" });
        }
        return res.status(response.status).json({ error: "Download error" });
      }

      // Get filename from Content-Disposition header
      const disposition = response.headers.get("content-disposition");
      const filename = disposition?.match(/filename="?([^"]+)"?/)?.[1] || "accessible.pdf";

      res.setHeader("Content-Type", "application/pdf");
      res.setHeader("Content-Disposition", `attachment; filename="${filename}"`);

      // Stream the PDF to the client
      response.body?.pipe(res);

    } catch (error) {
      console.error("Download error:", error);
      return res.status(500).json({ error: "Internal server error" });
    }
  });

  /**
   * GET /api/convert-pptx/jobs/:jobId/report
   * Get the validation report for a job
   */
  app.get("/api/convert-pptx/jobs/:jobId/report", async (req: Request, res: Response) => {
    try {
      const { jobId } = req.params;
      const format = req.query.format || "json";

      const response = await fetch(`${PDFUA_SERVICE_URL}/jobs/${jobId}/report?format=${format}`);

      if (!response.ok) {
        return res.status(response.status).json({ error: "Report not available" });
      }

      if (format === "html") {
        res.setHeader("Content-Type", "text/html");
        const html = await response.text();
        return res.send(html);
      }

      const report = await response.json();
      return res.json(report);

    } catch (error) {
      console.error("Report error:", error);
      return res.status(500).json({ error: "Internal server error" });
    }
  });

  /**
   * GET /api/convert-pptx/health
   * Health check for the PDF/UA service
   */
  app.get("/api/convert-pptx/health", async (_req: Request, res: Response) => {
    try {
      const response = await fetch(`${PDFUA_SERVICE_URL}/health`);

      if (!response.ok) {
        return res.status(503).json({
          status: "unavailable",
          message: "PDF/UA service not responding"
        });
      }

      const health = await response.json();
      return res.json({
        status: "ok",
        pdfua_service: health
      });

    } catch (error) {
      return res.status(503).json({
        status: "unavailable",
        message: "PDF/UA service connection failed"
      });
    }
  });

  console.log("PPTX to PDF/UA routes registered");
}
