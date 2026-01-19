#!/usr/bin/env python3
"""
Standalone demo server for voxdrop Web UI.
"""

import http.server
import socketserver
import json
import uuid
import threading
import time
import io
from pathlib import Path

PORT = 8888
STATIC_DIR = Path(__file__).parent / "services/python/src/app/static"

jobs = {}

class DemoHandler(http.server.BaseHTTPRequestHandler):

    def do_GET(self):
        if self.path == "/" or self.path == "/index.html":
            self.serve_file(STATIC_DIR / "index.html", "text/html")
        elif self.path == "/health":
            self.send_json({"status": "ok", "services": {"demo": "running"}})
        elif "/jobs/" in self.path and "download" in self.path:
            self.serve_demo_pdf()
        elif "/jobs/" in self.path and "report" in self.path:
            self.send_html("<h1>Demo Report</h1><p>PDF/UA Validierung: PASSED</p>")
        elif self.path.startswith("/jobs/"):
            job_id = self.path.split("/")[2].split("?")[0]
            if job_id in jobs:
                self.send_json(jobs[job_id])
            else:
                self.send_error(404)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path == "/convert":
            try:
                content_length = int(self.headers.get('Content-Length', 0))
                if content_length > 0:
                    # Read the data (we don't actually process it in demo)
                    self.rfile.read(content_length)

                # Create job
                job_id = uuid.uuid4().hex[:16]
                jobs[job_id] = {
                    "id": job_id,
                    "status": "running",
                    "progress": {
                        "phase": "init",
                        "percentage": 0,
                        "total_slides": 5,
                        "processed_slides": 0,
                        "current_slide": 0
                    },
                    "result": None
                }

                # Simulate in background
                t = threading.Thread(target=self.simulate, args=(job_id,), daemon=True)
                t.start()

                self.send_json({
                    "job_id": job_id,
                    "status": "accepted",
                    "message": "Demo conversion started"
                })
            except Exception as e:
                print(f"Error: {e}")
                self.send_json({"error": str(e)}, status=500)
        else:
            self.send_error(404)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()

    def simulate(self, job_id):
        phases = [
            ("parsing", 10), ("rendering", 25), ("ocr", 45),
            ("vlm", 70), ("pdfua", 90), ("validate", 100)
        ]
        for phase, pct in phases:
            time.sleep(2)
            if job_id in jobs:
                jobs[job_id]["progress"]["phase"] = phase
                jobs[job_id]["progress"]["percentage"] = pct

        time.sleep(1)
        if job_id in jobs:
            jobs[job_id]["status"] = "completed"
            jobs[job_id]["result"] = {
                "success": True,
                "pdfua_compliant": True,
                "processing_time_seconds": 12
            }

    def send_json(self, data, status=200):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def send_html(self, html):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(html.encode())

    def serve_file(self, path, content_type):
        try:
            with open(path, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(content)
        except FileNotFoundError:
            self.send_error(404)

    def serve_demo_pdf(self):
        pdf = b"""%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R/Resources<<>>>>endobj
xref
0 4
0000000000 65535 f
0000000009 00000 n
0000000052 00000 n
0000000101 00000 n
trailer<</Size 4/Root 1 0 R>>
startxref
178
%%EOF"""
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Disposition", "attachment; filename=demo_accessible.pdf")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(pdf)

    def log_message(self, format, *args):
        print(f"[{self.log_date_time_string()}] {args[0]}")


class ReusableTCPServer(socketserver.TCPServer):
    allow_reuse_address = True


if __name__ == "__main__":
    print(f"""
╔════════════════════════════════════════════════════╗
║  🚀 voxdrop Demo Server                            ║
║                                                    ║
║  Browser: http://localhost:{PORT}                   ║
║                                                    ║
║  Ctrl+C zum Beenden                                ║
╚════════════════════════════════════════════════════╝
""")

    with ReusableTCPServer(("", PORT), DemoHandler) as httpd:
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n👋 Beendet")
