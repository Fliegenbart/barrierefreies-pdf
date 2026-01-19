"""
Pipeline Orchestrator - Async DAG runner with stage scheduling and semaphores.

Implements the core pipeline logic:
- Stage A: Parse PPTX parallel to Render (LibreOffice)
- Stage B: OCR as soon as slide PNG is ready
- Stage C: Layout/Order heuristics when OCR + Evidence ready
- Stage D: VLM Semantics (GPU exclusive)
- Stage E: Optimizer + QA/Repair
- Stage F: HTML -> PDF/UA -> veraPDF -> Repair -> Final
"""

import asyncio
from pathlib import Path
from typing import Optional, Any
from dataclasses import dataclass, field
from datetime import datetime
from contextlib import asynccontextmanager

from ..config import get_config
from ..safe_logging import get_logger, log_event
from ..jobs import Job, JobStatus, JobPhase, JobResult, get_job_manager
from .bus import EventBus, EventType, Event, get_event_bus


@dataclass
class SlideState:
    """Tracks the processing state of a single slide."""
    slide_num: int
    png_ready: bool = False
    png_path: Optional[Path] = None
    ocr_done: bool = False
    ocr_result: Optional[dict] = None
    evidence_ready: bool = False
    evidence_pack: Optional[dict] = None
    layout_done: bool = False
    layout_result: Optional[dict] = None
    vlm_done: bool = False
    vlm_result: Optional[dict] = None
    optimized: bool = False


@dataclass
class PipelineState:
    """Tracks the overall pipeline state for a job."""
    job_id: str
    total_slides: int = 0
    slides: dict[int, SlideState] = field(default_factory=dict)
    pptx_parsed: bool = False
    pptx_data: Optional[dict] = None
    pdf_rendered: bool = False
    pdf_path: Optional[Path] = None
    all_ocr_done: bool = False
    all_vlm_done: bool = False
    html_rendered: bool = False
    html_path: Optional[Path] = None
    pdf_ua_path: Optional[Path] = None
    verapdf_passed: bool = False
    verapdf_errors: list[dict] = field(default_factory=list)
    repair_iteration: int = 0
    final_result: Optional[JobResult] = None
    started_at: datetime = field(default_factory=datetime.utcnow)


class PipelineOrchestrator:
    """
    Orchestrates the async pipeline execution with proper concurrency control.

    Key features:
    - GPU tasks (VLM) run serialized (Semaphore(1))
    - OCR tasks run in parallel (Semaphore(cpu_cores//2))
    - Events trigger dependent tasks automatically
    """

    def __init__(self):
        self.config = get_config()
        self.logger = get_logger("orchestrator")
        self.event_bus = get_event_bus()
        self.job_manager = get_job_manager()

        # Concurrency controls
        self._ocr_semaphore = asyncio.Semaphore(self.config.pipeline.ocr_workers)
        self._vlm_semaphore = asyncio.Semaphore(self.config.pipeline.vlm_workers)
        self._render_semaphore = asyncio.Semaphore(self.config.pipeline.render_workers)

        # Active pipelines
        self._states: dict[str, PipelineState] = {}
        self._tasks: dict[str, list[asyncio.Task]] = {}

        # Setup event handlers
        self._setup_event_handlers()

    def _setup_event_handlers(self) -> None:
        """Register event handlers for pipeline coordination."""
        self.event_bus.subscribe(EventType.SLIDE_PNG_READY, self._on_slide_png_ready)
        self.event_bus.subscribe(EventType.OCR_COMPLETED, self._on_ocr_completed)
        self.event_bus.subscribe(EventType.EVIDENCE_PACK_READY, self._on_evidence_ready)
        self.event_bus.subscribe(EventType.LAYOUT_ANALYZED, self._on_layout_analyzed)
        self.event_bus.subscribe(EventType.VLM_COMPLETED, self._on_vlm_completed)
        self.event_bus.subscribe(EventType.ALL_OCR_COMPLETED, self._on_all_ocr_completed)

    async def run_pipeline(self, job: Job) -> JobResult:
        """
        Execute the full pipeline for a job.

        Args:
            job: The job to process

        Returns:
            JobResult with processing outcome
        """
        job_id = job.id
        self.logger.info(f"Starting pipeline for job {job_id}")

        # Initialize state
        state = PipelineState(job_id=job_id)
        self._states[job_id] = state
        self._tasks[job_id] = []

        try:
            await self.job_manager.update_status(job_id, JobStatus.RUNNING, JobPhase.INIT)
            await self.event_bus.emit_simple(EventType.JOB_STARTED, job_id)

            # Stage A: Parse PPTX and Render PDF in parallel
            parse_task = asyncio.create_task(
                self._stage_parse_pptx(job, state),
                name=f"{job_id}_parse"
            )
            render_task = asyncio.create_task(
                self._stage_render_pdf(job, state),
                name=f"{job_id}_render"
            )
            self._tasks[job_id].extend([parse_task, render_task])

            # Wait for both to complete
            await asyncio.gather(parse_task, render_task)

            # Wait for all slides to be processed through VLM
            await self._wait_for_all_vlm(job_id, state)

            # Stage E: Optimization
            await self._stage_optimize(job, state)

            # Stage F: HTML -> PDF/UA -> Validate -> Repair loop
            await self._stage_finalize(job, state)

            # Build result
            result = self._build_result(state)
            await self.job_manager.set_result(job_id, result)
            await self.event_bus.emit_simple(
                EventType.JOB_COMPLETED, job_id,
                success=result.success,
                pdfua_compliant=result.pdfua_compliant
            )

            return result

        except Exception as e:
            self.logger.error(f"Pipeline failed for job {job_id}: {e}")
            await self.event_bus.emit_simple(EventType.JOB_FAILED, job_id, error=str(e))
            await self.job_manager.update_status(job_id, JobStatus.FAILED)
            raise

        finally:
            # Cleanup
            self._states.pop(job_id, None)
            self._tasks.pop(job_id, None)

    async def _stage_parse_pptx(self, job: Job, state: PipelineState) -> None:
        """Stage A1: Deep PPTX parsing."""
        await self.job_manager.update_progress(job.id, phase=JobPhase.PARSING)

        from .evidence.pptx_parse import parse_pptx
        from .evidence.styles import analyze_styles

        input_path = Path(job.input_file)

        # Parse PPTX
        pptx_data = await parse_pptx(input_path)
        state.pptx_data = pptx_data
        state.total_slides = pptx_data.get("slide_count", 0)

        # Initialize slide states
        for i in range(1, state.total_slides + 1):
            state.slides[i] = SlideState(slide_num=i)

        await self.job_manager.update_progress(
            job.id, total_slides=state.total_slides
        )

        # Analyze styles
        style_signals = await analyze_styles(pptx_data)
        pptx_data["style_signals"] = style_signals

        state.pptx_parsed = True
        await self.event_bus.emit_simple(
            EventType.PPTX_PARSED, job.id,
            slide_count=state.total_slides
        )

        log_event(self.logger, "info", "pptx_parsed",
                  job_id=job.id, slides=state.total_slides)

    async def _stage_render_pdf(self, job: Job, state: PipelineState) -> None:
        """Stage A2: Render PPTX to PDF, then stream PNGs."""
        await self.job_manager.update_progress(job.id, phase=JobPhase.RENDERING)

        from .evidence.render_lo import render_pptx_to_pdf
        from .evidence.render_pdf_png import stream_pdf_to_pngs

        input_path = Path(job.input_file)
        workspace = job.workspace

        async with self._render_semaphore:
            # Render to PDF
            pdf_path = await render_pptx_to_pdf(
                input_path,
                workspace.render_dir / "slides.pdf"
            )
            state.pdf_path = pdf_path
            state.pdf_rendered = True

            await self.event_bus.emit_simple(
                EventType.PDF_RENDERED, job.id,
                pdf_path=str(pdf_path)
            )

            # Stream PNGs - this emits SLIDE_PNG_READY events
            async for slide_num, png_path in stream_pdf_to_pngs(
                pdf_path,
                workspace.slides_dir,
                job.id,
                self.event_bus
            ):
                # Update slide state
                if slide_num in state.slides:
                    state.slides[slide_num].png_ready = True
                    state.slides[slide_num].png_path = png_path

            await self.event_bus.emit_simple(
                EventType.ALL_SLIDES_RENDERED, job.id
            )

    async def _on_slide_png_ready(self, event: Event) -> None:
        """Handle SLIDE_PNG_READY - trigger OCR immediately."""
        job_id = event.job_id
        slide_num = event.slide_num
        png_path = Path(event.payload.get("png_path", ""))

        state = self._states.get(job_id)
        if not state or slide_num is None:
            return

        # Start OCR task
        task = asyncio.create_task(
            self._run_ocr(job_id, slide_num, png_path),
            name=f"{job_id}_ocr_{slide_num}"
        )
        if job_id in self._tasks:
            self._tasks[job_id].append(task)

    async def _run_ocr(self, job_id: str, slide_num: int, png_path: Path) -> None:
        """Run OCR on a single slide with semaphore control."""
        from .evidence.ocr import run_ocr

        await self.event_bus.emit_simple(
            EventType.OCR_STARTED, job_id, slide_num=slide_num
        )

        async with self._ocr_semaphore:
            try:
                ocr_result = await run_ocr(png_path)

                state = self._states.get(job_id)
                if state and slide_num in state.slides:
                    state.slides[slide_num].ocr_done = True
                    state.slides[slide_num].ocr_result = ocr_result

                await self.event_bus.emit_simple(
                    EventType.OCR_COMPLETED, job_id,
                    slide_num=slide_num,
                    block_count=len(ocr_result.get("blocks", []))
                )

            except Exception as e:
                self.logger.error(f"OCR failed for slide {slide_num}: {e}")
                await self.event_bus.emit_simple(
                    EventType.ERROR, job_id,
                    slide_num=slide_num,
                    stage="ocr",
                    error=str(e)
                )

    async def _on_ocr_completed(self, event: Event) -> None:
        """Handle OCR_COMPLETED - build evidence pack if PPTX parsed."""
        job_id = event.job_id
        slide_num = event.slide_num

        state = self._states.get(job_id)
        if not state or slide_num is None:
            return

        # Check if we can build evidence pack
        if state.pptx_parsed and state.slides[slide_num].ocr_done:
            task = asyncio.create_task(
                self._build_evidence_pack(job_id, slide_num),
                name=f"{job_id}_evidence_{slide_num}"
            )
            if job_id in self._tasks:
                self._tasks[job_id].append(task)

        # Check if all OCR is done
        all_done = all(s.ocr_done for s in state.slides.values())
        if all_done and not state.all_ocr_done:
            state.all_ocr_done = True
            await self.event_bus.emit_simple(EventType.ALL_OCR_COMPLETED, job_id)

    async def _build_evidence_pack(self, job_id: str, slide_num: int) -> None:
        """Build evidence pack for a slide."""
        from .evidence.evidence_pack import build_evidence_pack

        state = self._states.get(job_id)
        if not state:
            return

        slide_state = state.slides.get(slide_num)
        if not slide_state:
            return

        evidence_pack = await build_evidence_pack(
            slide_num=slide_num,
            pptx_data=state.pptx_data,
            ocr_result=slide_state.ocr_result,
            png_path=slide_state.png_path
        )

        slide_state.evidence_ready = True
        slide_state.evidence_pack = evidence_pack

        await self.event_bus.emit_simple(
            EventType.EVIDENCE_PACK_READY, job_id,
            slide_num=slide_num
        )

    async def _on_evidence_ready(self, event: Event) -> None:
        """Handle EVIDENCE_PACK_READY - run layout analysis."""
        job_id = event.job_id
        slide_num = event.slide_num

        state = self._states.get(job_id)
        if not state or slide_num is None:
            return

        task = asyncio.create_task(
            self._analyze_layout(job_id, slide_num),
            name=f"{job_id}_layout_{slide_num}"
        )
        if job_id in self._tasks:
            self._tasks[job_id].append(task)

    async def _analyze_layout(self, job_id: str, slide_num: int) -> None:
        """Analyze layout and reading order for a slide."""
        from .analysis.layout import analyze_layout

        state = self._states.get(job_id)
        if not state:
            return

        slide_state = state.slides.get(slide_num)
        if not slide_state or not slide_state.evidence_pack:
            return

        layout_result = await analyze_layout(slide_state.evidence_pack)
        slide_state.layout_done = True
        slide_state.layout_result = layout_result

        await self.event_bus.emit_simple(
            EventType.LAYOUT_ANALYZED, job_id,
            slide_num=slide_num,
            confidence=layout_result.get("confidence", 0)
        )

    async def _on_layout_analyzed(self, event: Event) -> None:
        """Handle LAYOUT_ANALYZED - trigger VLM if ready."""
        job_id = event.job_id
        slide_num = event.slide_num

        state = self._states.get(job_id)
        if not state or slide_num is None:
            return

        # VLM runs serialized via semaphore
        task = asyncio.create_task(
            self._run_vlm(job_id, slide_num),
            name=f"{job_id}_vlm_{slide_num}"
        )
        if job_id in self._tasks:
            self._tasks[job_id].append(task)

    async def _run_vlm(self, job_id: str, slide_num: int) -> None:
        """Run VLM analysis on a slide (GPU exclusive)."""
        from .analysis.vlm_qwen import analyze_slide_vlm

        await self.event_bus.emit_simple(
            EventType.VLM_STARTED, job_id, slide_num=slide_num
        )

        # GPU exclusive access
        async with self._vlm_semaphore:
            await self.job_manager.update_progress(
                job_id, phase=JobPhase.VLM, current_slide=slide_num
            )

            state = self._states.get(job_id)
            if not state:
                return

            slide_state = state.slides.get(slide_num)
            if not slide_state:
                return

            try:
                vlm_result = await analyze_slide_vlm(
                    evidence_pack=slide_state.evidence_pack,
                    layout_result=slide_state.layout_result,
                    png_path=slide_state.png_path
                )

                slide_state.vlm_done = True
                slide_state.vlm_result = vlm_result

                await self.job_manager.update_progress(
                    job_id, processed_slides=sum(
                        1 for s in state.slides.values() if s.vlm_done
                    )
                )

                await self.event_bus.emit_simple(
                    EventType.VLM_COMPLETED, job_id, slide_num=slide_num
                )

            except Exception as e:
                self.logger.error(f"VLM failed for slide {slide_num}: {e}")
                await self.event_bus.emit_simple(
                    EventType.ERROR, job_id,
                    slide_num=slide_num,
                    stage="vlm",
                    error=str(e)
                )

    async def _on_vlm_completed(self, event: Event) -> None:
        """Handle VLM_COMPLETED - mark slide as fully analyzed."""
        job_id = event.job_id
        slide_num = event.slide_num

        state = self._states.get(job_id)
        if not state or slide_num is None:
            return

        await self.event_bus.emit_simple(
            EventType.SLIDE_ANALYSIS_COMPLETE, job_id, slide_num=slide_num
        )

        # Check if all VLM done
        all_done = all(s.vlm_done for s in state.slides.values())
        if all_done:
            state.all_vlm_done = True

    async def _on_all_ocr_completed(self, event: Event) -> None:
        """Handle ALL_OCR_COMPLETED event."""
        log_event(self.logger, "info", "all_ocr_completed", job_id=event.job_id)

    async def _wait_for_all_vlm(self, job_id: str, state: PipelineState) -> None:
        """Wait for all VLM tasks to complete."""
        while not state.all_vlm_done:
            await asyncio.sleep(0.1)
            # Check for any failures
            state = self._states.get(job_id)
            if not state:
                raise RuntimeError("Pipeline state lost")

    async def _stage_optimize(self, job: Job, state: PipelineState) -> None:
        """Stage E: Run optimizer on all slides."""
        await self.job_manager.update_progress(job.id, phase=JobPhase.OPTIMIZE)
        await self.event_bus.emit_simple(EventType.OPTIMIZATION_STARTED, job.id)

        from .optimize.optimizer import optimize_slides

        optimized_data = await optimize_slides(
            slides={num: s.vlm_result for num, s in state.slides.items()},
            pptx_data=state.pptx_data
        )

        for slide_num, optimized in optimized_data.items():
            if slide_num in state.slides:
                state.slides[slide_num].vlm_result = optimized
                state.slides[slide_num].optimized = True

        await self.event_bus.emit_simple(EventType.OPTIMIZATION_COMPLETED, job.id)

    async def _stage_finalize(self, job: Job, state: PipelineState) -> None:
        """Stage F: HTML -> PDF/UA -> Validate -> Repair loop."""
        max_repairs = self.config.pipeline.max_repair_iterations

        for iteration in range(max_repairs + 1):
            state.repair_iteration = iteration

            # Render HTML
            await self._render_html(job, state)

            # Generate PDF/UA
            await self._render_pdfua(job, state)

            # Validate with veraPDF
            await self._validate_verapdf(job, state)

            if state.verapdf_passed:
                break

            if iteration < max_repairs:
                # Attempt repair
                await self._run_repair(job, state)
            else:
                log_event(self.logger, "warning", "max_repairs_reached",
                          job_id=job.id, errors=len(state.verapdf_errors))

    async def _render_html(self, job: Job, state: PipelineState) -> None:
        """Render semantic HTML from analyzed slides."""
        await self.job_manager.update_progress(job.id, phase=JobPhase.PDFUA)

        from .render_out.html_render import render_html

        html_path = await render_html(
            slides={num: s.vlm_result for num, s in state.slides.items()},
            pptx_data=state.pptx_data,
            output_dir=job.workspace.render_dir
        )

        state.html_path = html_path
        state.html_rendered = True

        await self.event_bus.emit_simple(
            EventType.HTML_RENDERED, job.id,
            html_path=str(html_path)
        )

    async def _render_pdfua(self, job: Job, state: PipelineState) -> None:
        """Generate PDF/UA from HTML."""
        from .render_out.pdfua_client import render_pdfua

        pdf_path = await render_pdfua(
            html_path=state.html_path,
            output_path=job.workspace.output_dir / "output.pdf",
            title=state.pptx_data.get("title", "Presentation"),
            lang=self.config.pdfua.default_lang
        )

        state.pdf_ua_path = pdf_path

        await self.event_bus.emit_simple(
            EventType.PDFUA_RENDERED, job.id,
            pdf_path=str(pdf_path)
        )

    async def _validate_verapdf(self, job: Job, state: PipelineState) -> None:
        """Validate PDF with veraPDF."""
        await self.job_manager.update_progress(job.id, phase=JobPhase.VALIDATE)
        await self.event_bus.emit_simple(EventType.VERAPDF_STARTED, job.id)

        from .validate.verapdf import validate_pdf

        result = await validate_pdf(state.pdf_ua_path)
        state.verapdf_passed = result["passed"]
        state.verapdf_errors = result.get("errors", [])

        await self.event_bus.emit_simple(
            EventType.VERAPDF_COMPLETED, job.id,
            passed=result["passed"],
            error_count=len(state.verapdf_errors)
        )

    async def _run_repair(self, job: Job, state: PipelineState) -> None:
        """Run repair based on veraPDF errors."""
        await self.job_manager.update_progress(
            job.id, phase=JobPhase.REPAIR,
            warning=f"Repair iteration {state.repair_iteration + 1}"
        )
        await self.event_bus.emit_simple(
            EventType.REPAIR_STARTED, job.id,
            iteration=state.repair_iteration
        )

        from .qa.repair import repair_from_errors

        await repair_from_errors(
            errors=state.verapdf_errors,
            slides=state.slides,
            html_path=state.html_path
        )

        await self.event_bus.emit_simple(
            EventType.REPAIR_COMPLETED, job.id,
            iteration=state.repair_iteration
        )

    def _build_result(self, state: PipelineState) -> JobResult:
        """Build the final job result."""
        processing_time = (datetime.utcnow() - state.started_at).total_seconds()

        return JobResult(
            success=True,
            pdfua_compliant=state.verapdf_passed,
            output_pdf=state.pdf_ua_path,
            accessible_html=state.html_path,
            verapdf_errors=state.verapdf_errors,
            warnings=[],  # Collect from state
            processing_time_seconds=processing_time
        )


# Global orchestrator instance
_orchestrator: Optional[PipelineOrchestrator] = None


def get_orchestrator() -> PipelineOrchestrator:
    """Get or create the global orchestrator."""
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = PipelineOrchestrator()
    return _orchestrator
