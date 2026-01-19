package com.voxdrop.pdfua;

import com.openhtmltopdf.pdfboxout.PdfRendererBuilder;
import com.openhtmltopdf.outputdevice.helper.BaseRendererBuilder;
import org.jsoup.Jsoup;
import org.jsoup.helper.W3CDom;
import org.jsoup.nodes.Document;
import org.springframework.core.io.ClassPathResource;
import org.springframework.stereotype.Service;
import org.w3c.dom.Element;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;

@Service
public class PdfRenderer {

    public byte[] renderHtmlToPdf(String html, String title, String lang) throws Exception {
        // Parse HTML with JSoup
        Document jsoupDoc = Jsoup.parse(html);
        jsoupDoc.outputSettings().syntax(Document.OutputSettings.Syntax.xml);

        // Ensure proper attributes for PDF/UA
        jsoupDoc.select("html").attr("lang", lang != null ? lang : "de");

        if (title != null && jsoupDoc.select("title").isEmpty()) {
            jsoupDoc.head().appendElement("title").text(title);
        }

        // Convert to W3C DOM
        W3CDom w3cDom = new W3CDom();
        org.w3c.dom.Document w3cDoc = w3cDom.fromJsoup(jsoupDoc);

        // Render to PDF
        try (ByteArrayOutputStream os = new ByteArrayOutputStream()) {
            PdfRendererBuilder builder = new PdfRendererBuilder();

            // Enable PDF/UA mode
            builder.usePdfUaAccessibility(true);
            builder.usePdfAConformance(PdfRendererBuilder.PdfAConformance.PDFA_3_A);

            // Set metadata
            builder.withW3cDocument(w3cDoc, "/");

            // Add fonts
            addFonts(builder);

            // Build PDF
            builder.toStream(os);
            builder.run();

            return os.toByteArray();
        }
    }

    private void addFonts(PdfRendererBuilder builder) {
        try {
            // Try to load NotoSans font
            ClassPathResource fontResource = new ClassPathResource("fonts/NotoSans-Regular.ttf");
            if (fontResource.exists()) {
                try (InputStream is = fontResource.getInputStream()) {
                    builder.useFont(() -> is, "Noto Sans");
                }
            }

            // Fallback to system fonts
            builder.useFont(
                () -> PdfRenderer.class.getResourceAsStream("/fonts/NotoSans-Regular.ttf"),
                "Noto Sans",
                400,
                BaseRendererBuilder.FontStyle.NORMAL,
                true
            );

        } catch (Exception e) {
            // Use default fonts if custom fonts fail
            System.err.println("Warning: Could not load custom fonts: " + e.getMessage());
        }
    }
}
