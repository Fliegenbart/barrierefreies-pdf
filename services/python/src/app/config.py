"""
Configuration management for voxdrop-pptx2pdfua.
All settings are loaded from environment variables with secure defaults.
"""

import os
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class GPUConfig:
    """GPU configuration for VLM inference."""
    device: str = "cuda:0"
    vlm_model: str = "Qwen/Qwen2.5-VL-7B-Instruct"
    quantization: str = "nf4"  # nf4 or gptq
    max_batch_size: int = 1


@dataclass
class OCRConfig:
    """OCR configuration - CPU only."""
    engine: str = "paddleocr"  # paddleocr or tesseract
    fallback_engine: str = "tesseract"
    use_gpu: bool = False  # MUST stay False - GPU reserved for VLM
    lang: str = "de+en"
    det_db_thresh: float = 0.3
    rec_batch_num: int = 6


@dataclass
class PipelineConfig:
    """Pipeline concurrency settings."""
    ocr_workers: int = field(default_factory=lambda: max(2, os.cpu_count() // 2))
    vlm_workers: int = 1  # STRICT: GPU serialized
    render_workers: int = 2
    max_repair_iterations: int = 2
    layout_confidence_threshold: float = 0.7


@dataclass
class JobConfig:
    """Job management settings."""
    tmpfs_base: Path = Path("/dev/shm/voxdrop")
    fallback_base: Path = Path("/data/jobs")
    output_base: Path = Path("/data/outputs")
    ttl_seconds: int = 3600  # 1 hour
    max_file_size_mb: int = 500
    cleanup_on_complete: bool = True


@dataclass
class LibreOfficeConfig:
    """LibreOffice listener configuration."""
    host: str = "127.0.0.1"
    port: int = 2002
    startup_timeout: int = 30
    render_timeout: int = 120


@dataclass
class PDFUAConfig:
    """PDF/UA Java service configuration."""
    service_url: str = "http://java-pdfua:8080"
    render_endpoint: str = "/render"
    timeout: int = 60
    default_lang: str = "de"
    font_family: str = "NotoSans"


@dataclass
class VeraPDFConfig:
    """veraPDF validation configuration."""
    executable: str = "verapdf"
    profile: str = "ua1"  # PDF/UA-1
    max_failures: int = 100
    timeout: int = 120


@dataclass
class SecurityConfig:
    """Security and DSGVO compliance settings."""
    safe_logging: bool = True
    log_pii: bool = False
    secure_delete: bool = True
    tenant_isolation: bool = True
    allowed_extensions: tuple = (".pptx",)
    max_slides: int = 200


@dataclass
class Config:
    """Main configuration container."""
    gpu: GPUConfig = field(default_factory=GPUConfig)
    ocr: OCRConfig = field(default_factory=OCRConfig)
    pipeline: PipelineConfig = field(default_factory=PipelineConfig)
    job: JobConfig = field(default_factory=JobConfig)
    libreoffice: LibreOfficeConfig = field(default_factory=LibreOfficeConfig)
    pdfua: PDFUAConfig = field(default_factory=PDFUAConfig)
    verapdf: VeraPDFConfig = field(default_factory=VeraPDFConfig)
    security: SecurityConfig = field(default_factory=SecurityConfig)

    debug: bool = False
    log_level: str = "INFO"

    @classmethod
    def from_env(cls) -> "Config":
        """Load configuration from environment variables."""
        config = cls()

        # GPU settings
        config.gpu.device = os.getenv("VD_GPU_DEVICE", config.gpu.device)
        config.gpu.vlm_model = os.getenv("VD_VLM_MODEL", config.gpu.vlm_model)
        config.gpu.quantization = os.getenv("VD_QUANTIZATION", config.gpu.quantization)

        # OCR settings
        config.ocr.engine = os.getenv("VD_OCR_ENGINE", config.ocr.engine)
        config.ocr.lang = os.getenv("VD_OCR_LANG", config.ocr.lang)
        config.ocr.use_gpu = False  # Always false

        # Pipeline settings
        if ocr_workers := os.getenv("VD_OCR_WORKERS"):
            config.pipeline.ocr_workers = int(ocr_workers)

        # Job settings
        if tmpfs := os.getenv("VD_TMPFS_BASE"):
            config.job.tmpfs_base = Path(tmpfs)
        if ttl := os.getenv("VD_JOB_TTL"):
            config.job.ttl_seconds = int(ttl)

        # LibreOffice settings
        config.libreoffice.host = os.getenv("VD_LO_HOST", config.libreoffice.host)
        if lo_port := os.getenv("VD_LO_PORT"):
            config.libreoffice.port = int(lo_port)

        # PDF/UA settings
        config.pdfua.service_url = os.getenv("VD_PDFUA_URL", config.pdfua.service_url)
        config.pdfua.default_lang = os.getenv("VD_PDFUA_LANG", config.pdfua.default_lang)

        # Security settings
        config.security.safe_logging = os.getenv("VD_SAFE_LOGGING", "true").lower() == "true"
        config.security.log_pii = os.getenv("VD_LOG_PII", "false").lower() == "true"

        # Debug
        config.debug = os.getenv("VD_DEBUG", "false").lower() == "true"
        config.log_level = os.getenv("VD_LOG_LEVEL", "INFO")

        return config


# Global config instance
_config: Optional[Config] = None


def get_config() -> Config:
    """Get or create the global configuration instance."""
    global _config
    if _config is None:
        _config = Config.from_env()
    return _config


def reset_config() -> None:
    """Reset configuration (for testing)."""
    global _config
    _config = None
