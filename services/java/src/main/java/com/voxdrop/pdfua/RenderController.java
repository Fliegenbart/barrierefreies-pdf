package com.voxdrop.pdfua;

import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;

@RestController
public class RenderController {

    private final PdfRenderer pdfRenderer;

    public RenderController(PdfRenderer pdfRenderer) {
        this.pdfRenderer = pdfRenderer;
    }

    @PostMapping("/render")
    public ResponseEntity<byte[]> renderPdf(@RequestBody RenderRequest request) {
        try {
            byte[] pdfBytes = pdfRenderer.renderHtmlToPdf(
                request.getHtml(),
                request.getTitle(),
                request.getLang()
            );

            HttpHeaders headers = new HttpHeaders();
            headers.setContentType(MediaType.APPLICATION_PDF);
            headers.setContentDispositionFormData("attachment", "output.pdf");

            return ResponseEntity.ok()
                .headers(headers)
                .body(pdfBytes);

        } catch (Exception e) {
            return ResponseEntity.internalServerError()
                .body(("Error: " + e.getMessage()).getBytes());
        }
    }

    @GetMapping("/health")
    public ResponseEntity<String> health() {
        return ResponseEntity.ok("{\"status\":\"ok\"}");
    }

    public static class RenderRequest {
        private String html;
        private String title;
        private String lang;

        public String getHtml() { return html; }
        public void setHtml(String html) { this.html = html; }
        public String getTitle() { return title; }
        public void setTitle(String title) { this.title = title; }
        public String getLang() { return lang; }
        public void setLang(String lang) { this.lang = lang; }
    }
}
