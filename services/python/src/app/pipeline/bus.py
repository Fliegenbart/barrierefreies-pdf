"""
In-process event bus for pipeline stage coordination.
Uses asyncio.Queue for non-blocking event delivery.
"""

import asyncio
from typing import Any, Callable, Coroutine, Optional
from dataclasses import dataclass, field
from enum import Enum
from datetime import datetime

from ..safe_logging import get_logger


class EventType(str, Enum):
    """Pipeline event types."""
    # Parsing events
    PPTX_PARSED = "pptx_parsed"
    SLIDE_METADATA_READY = "slide_metadata_ready"

    # Rendering events
    PDF_RENDERED = "pdf_rendered"
    SLIDE_PNG_READY = "slide_png_ready"
    ALL_SLIDES_RENDERED = "all_slides_rendered"

    # OCR events
    OCR_STARTED = "ocr_started"
    OCR_COMPLETED = "ocr_completed"
    ALL_OCR_COMPLETED = "all_ocr_completed"

    # Evidence events
    EVIDENCE_PACK_READY = "evidence_pack_ready"

    # Analysis events
    LAYOUT_ANALYZED = "layout_analyzed"
    VLM_STARTED = "vlm_started"
    VLM_COMPLETED = "vlm_completed"
    SLIDE_ANALYSIS_COMPLETE = "slide_analysis_complete"

    # Optimization events
    OPTIMIZATION_STARTED = "optimization_started"
    OPTIMIZATION_COMPLETED = "optimization_completed"

    # QA events
    QA_CHECK_STARTED = "qa_check_started"
    QA_CHECK_COMPLETED = "qa_check_completed"
    REPAIR_STARTED = "repair_started"
    REPAIR_COMPLETED = "repair_completed"

    # Render events
    HTML_RENDERED = "html_rendered"
    PDFUA_RENDERED = "pdfua_rendered"

    # Validation events
    VERAPDF_STARTED = "verapdf_started"
    VERAPDF_COMPLETED = "verapdf_completed"

    # Job events
    JOB_STARTED = "job_started"
    JOB_COMPLETED = "job_completed"
    JOB_FAILED = "job_failed"

    # Error events
    ERROR = "error"
    WARNING = "warning"


@dataclass
class Event:
    """Pipeline event with payload."""
    type: EventType
    job_id: str
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=datetime.utcnow)
    slide_num: Optional[int] = None

    def __str__(self) -> str:
        slide_info = f" slide={self.slide_num}" if self.slide_num else ""
        return f"Event({self.type.value}{slide_info})"


# Type alias for event handlers
EventHandler = Callable[[Event], Coroutine[Any, Any, None]]


class EventBus:
    """
    Async event bus for coordinating pipeline stages.

    Supports:
    - Multiple subscribers per event type
    - Wildcard subscriptions (receive all events)
    - Per-job event filtering
    - Event history (limited)
    """

    def __init__(self, max_history: int = 1000):
        self.logger = get_logger("event_bus")
        self._subscribers: dict[EventType, list[EventHandler]] = {}
        self._wildcard_subscribers: list[EventHandler] = []
        self._queue: asyncio.Queue[Event] = asyncio.Queue()
        self._history: list[Event] = []
        self._max_history = max_history
        self._running = False
        self._dispatch_task: Optional[asyncio.Task] = None

    def subscribe(
        self,
        event_type: Optional[EventType],
        handler: EventHandler
    ) -> None:
        """
        Subscribe to events of a specific type.
        If event_type is None, subscribe to all events.
        """
        if event_type is None:
            self._wildcard_subscribers.append(handler)
        else:
            if event_type not in self._subscribers:
                self._subscribers[event_type] = []
            self._subscribers[event_type].append(handler)

    def unsubscribe(
        self,
        event_type: Optional[EventType],
        handler: EventHandler
    ) -> None:
        """Unsubscribe from events."""
        if event_type is None:
            if handler in self._wildcard_subscribers:
                self._wildcard_subscribers.remove(handler)
        else:
            if event_type in self._subscribers:
                if handler in self._subscribers[event_type]:
                    self._subscribers[event_type].remove(handler)

    async def emit(self, event: Event) -> None:
        """Emit an event to the bus."""
        await self._queue.put(event)

        # Also store in history
        self._history.append(event)
        if len(self._history) > self._max_history:
            self._history = self._history[-self._max_history:]

    async def emit_simple(
        self,
        event_type: EventType,
        job_id: str,
        slide_num: Optional[int] = None,
        **payload
    ) -> None:
        """Convenience method to emit an event with keyword arguments."""
        event = Event(
            type=event_type,
            job_id=job_id,
            slide_num=slide_num,
            payload=payload
        )
        await self.emit(event)

    async def _dispatch_loop(self) -> None:
        """Main dispatch loop that delivers events to subscribers."""
        while self._running:
            try:
                event = await asyncio.wait_for(
                    self._queue.get(),
                    timeout=0.1
                )

                # Get handlers for this event type
                handlers = list(self._wildcard_subscribers)
                if event.type in self._subscribers:
                    handlers.extend(self._subscribers[event.type])

                # Dispatch to all handlers concurrently
                if handlers:
                    tasks = [
                        asyncio.create_task(self._safe_call(handler, event))
                        for handler in handlers
                    ]
                    await asyncio.gather(*tasks, return_exceptions=True)

                self._queue.task_done()

            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.logger.error(f"Error in dispatch loop: {e}")

    async def _safe_call(self, handler: EventHandler, event: Event) -> None:
        """Safely call a handler, catching exceptions."""
        try:
            await handler(event)
        except Exception as e:
            self.logger.error(f"Handler error for {event.type}: {e}")

    async def start(self) -> None:
        """Start the event dispatch loop."""
        if self._running:
            return
        self._running = True
        self._dispatch_task = asyncio.create_task(self._dispatch_loop())
        self.logger.info("Event bus started")

    async def stop(self) -> None:
        """Stop the event dispatch loop."""
        self._running = False
        if self._dispatch_task:
            self._dispatch_task.cancel()
            try:
                await self._dispatch_task
            except asyncio.CancelledError:
                pass
        self.logger.info("Event bus stopped")

    def get_history(
        self,
        job_id: Optional[str] = None,
        event_type: Optional[EventType] = None,
        limit: int = 100
    ) -> list[Event]:
        """Get event history with optional filtering."""
        events = self._history

        if job_id:
            events = [e for e in events if e.job_id == job_id]
        if event_type:
            events = [e for e in events if e.type == event_type]

        return events[-limit:]

    async def wait_for(
        self,
        event_type: EventType,
        job_id: str,
        timeout: Optional[float] = None,
        slide_num: Optional[int] = None
    ) -> Event:
        """
        Wait for a specific event to occur.

        Args:
            event_type: The type of event to wait for
            job_id: The job ID to filter on
            timeout: Maximum time to wait in seconds
            slide_num: Optional slide number to filter on

        Returns:
            The matching event

        Raises:
            asyncio.TimeoutError if timeout is reached
        """
        result_event: Optional[Event] = None
        received = asyncio.Event()

        async def waiter(event: Event) -> None:
            nonlocal result_event
            if (event.type == event_type and
                event.job_id == job_id and
                (slide_num is None or event.slide_num == slide_num)):
                result_event = event
                received.set()

        self.subscribe(event_type, waiter)
        try:
            await asyncio.wait_for(received.wait(), timeout=timeout)
            return result_event  # type: ignore
        finally:
            self.unsubscribe(event_type, waiter)


# Global event bus instance
_event_bus: Optional[EventBus] = None


def get_event_bus() -> EventBus:
    """Get or create the global event bus."""
    global _event_bus
    if _event_bus is None:
        _event_bus = EventBus()
    return _event_bus


async def init_event_bus() -> EventBus:
    """Initialize and start the global event bus."""
    bus = get_event_bus()
    await bus.start()
    return bus


async def shutdown_event_bus() -> None:
    """Shutdown the global event bus."""
    global _event_bus
    if _event_bus:
        await _event_bus.stop()
        _event_bus = None
