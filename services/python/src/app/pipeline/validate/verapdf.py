"""
veraPDF validation for PDF/UA compliance.
"""

import asyncio
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from dataclasses import dataclass, field

from ...config import get_config
from ...safe_logging import get_logger


logger = get_logger("verapdf")


@dataclass
class ValidationError:
    """A single validation error from veraPDF."""
    rule_id: str
    severity: str
    message: str
    location: str = ""
    context: str = ""

    def to_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "message": self.message,
            "location": self.location,
            "context": self.context,
        }


@dataclass
class ValidationResult:
    """Result of veraPDF validation."""
    passed: bool
    profile: str
    errors: list[ValidationError] = field(default_factory=list)
    warnings: list[ValidationError] = field(default_factory=list)
    total_checks: int = 0
    passed_checks: int = 0

    def to_dict(self) -> dict:
        return {
            "passed": self.passed,
            "profile": self.profile,
            "errors": [e.to_dict() for e in self.errors],
            "warnings": [w.to_dict() for w in self.warnings],
            "total_checks": self.total_checks,
            "passed_checks": self.passed_checks,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
        }


async def validate_pdf(
    pdf_path: Path,
    profile: str = None
) -> dict:
    """
    Validate a PDF file with veraPDF.

    Args:
        pdf_path: Path to PDF file
        profile: Validation profile (default: ua1 for PDF/UA-1)

    Returns:
        Validation result dictionary
    """
    config = get_config().verapdf
    profile = profile or config.profile

    # Build command
    cmd = [
        config.executable,
        "--format", "xml",
        "--flavour", profile,
        str(pdf_path),
    ]

    logger.debug(f"Running veraPDF: {' '.join(cmd)}")

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    try:
        stdout, stderr = await asyncio.wait_for(
            proc.communicate(),
            timeout=config.timeout
        )
    except asyncio.TimeoutError:
        proc.kill()
        logger.error(f"veraPDF timeout after {config.timeout}s")
        return ValidationResult(
            passed=False,
            profile=profile,
            errors=[ValidationError(
                rule_id="TIMEOUT",
                severity="error",
                message=f"Validation timed out after {config.timeout}s",
            )],
        ).to_dict()

    if proc.returncode not in (0, 1):  # 1 = validation failures found
        error_msg = stderr.decode() if stderr else "Unknown error"
        logger.error(f"veraPDF failed: {error_msg}")
        return ValidationResult(
            passed=False,
            profile=profile,
            errors=[ValidationError(
                rule_id="EXECUTION_ERROR",
                severity="error",
                message=f"veraPDF execution failed: {error_msg}",
            )],
        ).to_dict()

    # Parse XML output
    result = _parse_verapdf_xml(stdout.decode(), profile)

    logger.info(
        f"veraPDF validation: {'PASSED' if result.passed else 'FAILED'} "
        f"({len(result.errors)} errors, {len(result.warnings)} warnings)"
    )

    return result.to_dict()


def _parse_verapdf_xml(xml_content: str, profile: str) -> ValidationResult:
    """Parse veraPDF XML output."""
    result = ValidationResult(passed=True, profile=profile)

    try:
        root = ET.fromstring(xml_content)

        # Find validation result
        for job in root.findall('.//job'):
            # Get validation report
            validation = job.find('.//validationReport')
            if validation is not None:
                result.profile = validation.get('profileName', profile)
                result.passed = validation.get('isCompliant', 'true').lower() == 'true'

                # Count checks
                details = validation.find('details')
                if details is not None:
                    result.passed_checks = int(details.get('passedChecks', 0))
                    result.total_checks = (
                        result.passed_checks +
                        int(details.get('failedChecks', 0))
                    )

                # Get rule violations
                for rule in validation.findall('.//rule'):
                    status = rule.get('status', '')
                    if status != 'passed':
                        rule_id = rule.get('clause', '') or rule.get('specification', '')
                        description = rule.find('description')
                        desc_text = description.text if description is not None else ''

                        # Get context from checks
                        for check in rule.findall('.//check'):
                            if check.get('status') == 'failed':
                                context = check.find('context')
                                context_text = context.text if context is not None else ''

                                location = check.find('location')
                                location_text = location.text if location is not None else ''

                                error = ValidationError(
                                    rule_id=rule_id,
                                    severity='error',
                                    message=desc_text,
                                    location=location_text,
                                    context=context_text,
                                )

                                result.errors.append(error)
                                result.passed = False

                                # Limit errors
                                if len(result.errors) >= get_config().verapdf.max_failures:
                                    break

    except ET.ParseError as e:
        logger.error(f"Failed to parse veraPDF XML: {e}")
        result.passed = False
        result.errors.append(ValidationError(
            rule_id="PARSE_ERROR",
            severity="error",
            message=f"Failed to parse validation output: {e}",
        ))

    return result


async def check_verapdf_available() -> bool:
    """Check if veraPDF is available."""
    config = get_config().verapdf

    try:
        proc = await asyncio.create_subprocess_exec(
            config.executable, "--version",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()
        return proc.returncode == 0

    except FileNotFoundError:
        return False
