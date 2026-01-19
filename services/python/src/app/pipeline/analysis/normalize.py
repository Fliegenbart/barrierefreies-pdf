"""
Bounding box normalization to 0..1000 scale.
Provides consistent coordinate space for VLM regardless of image resolution.
"""

from typing import Union
from dataclasses import dataclass


@dataclass
class BBoxNormalized:
    """Normalized bounding box (0..1000 scale)."""
    x1: int
    y1: int
    x2: int
    y2: int

    @property
    def width(self) -> int:
        return self.x2 - self.x1

    @property
    def height(self) -> int:
        return self.y2 - self.y1

    @property
    def center_x(self) -> int:
        return (self.x1 + self.x2) // 2

    @property
    def center_y(self) -> int:
        return (self.y1 + self.y2) // 2

    @property
    def area(self) -> int:
        return self.width * self.height

    def to_list(self) -> list[int]:
        return [self.x1, self.y1, self.x2, self.y2]

    def __str__(self) -> str:
        return f"[{self.x1}, {self.y1}, {self.x2}, {self.y2}]"


def normalize_bbox(
    bbox_px: list[int],
    image_width: int,
    image_height: int,
    target_scale: int = 1000
) -> list[int]:
    """
    Normalize a pixel bounding box to 0..target_scale.

    Args:
        bbox_px: [x1, y1, x2, y2] in pixels
        image_width: Image width in pixels
        image_height: Image height in pixels
        target_scale: Target scale (default 1000)

    Returns:
        Normalized [x1, y1, x2, y2] in 0..target_scale
    """
    if image_width <= 0 or image_height <= 0:
        return [0, 0, 0, 0]

    x1, y1, x2, y2 = bbox_px

    norm_x1 = int(x1 / image_width * target_scale)
    norm_y1 = int(y1 / image_height * target_scale)
    norm_x2 = int(x2 / image_width * target_scale)
    norm_y2 = int(y2 / image_height * target_scale)

    # Clamp to valid range
    norm_x1 = max(0, min(target_scale, norm_x1))
    norm_y1 = max(0, min(target_scale, norm_y1))
    norm_x2 = max(0, min(target_scale, norm_x2))
    norm_y2 = max(0, min(target_scale, norm_y2))

    return [norm_x1, norm_y1, norm_x2, norm_y2]


def denormalize_bbox(
    bbox_n: list[int],
    image_width: int,
    image_height: int,
    source_scale: int = 1000
) -> list[int]:
    """
    Convert normalized bounding box back to pixels.

    Args:
        bbox_n: Normalized [x1, y1, x2, y2]
        image_width: Target image width in pixels
        image_height: Target image height in pixels
        source_scale: Source scale (default 1000)

    Returns:
        [x1, y1, x2, y2] in pixels
    """
    x1, y1, x2, y2 = bbox_n

    px_x1 = int(x1 / source_scale * image_width)
    px_y1 = int(y1 / source_scale * image_height)
    px_x2 = int(x2 / source_scale * image_width)
    px_y2 = int(y2 / source_scale * image_height)

    return [px_x1, px_y1, px_x2, px_y2]


def calculate_iou_normalized(
    bbox1: list[int],
    bbox2: list[int]
) -> float:
    """
    Calculate IoU between two normalized bounding boxes.

    Args:
        bbox1: First bbox [x1, y1, x2, y2]
        bbox2: Second bbox [x1, y1, x2, y2]

    Returns:
        IoU value between 0 and 1
    """
    x1 = max(bbox1[0], bbox2[0])
    y1 = max(bbox1[1], bbox2[1])
    x2 = min(bbox1[2], bbox2[2])
    y2 = min(bbox1[3], bbox2[3])

    if x2 <= x1 or y2 <= y1:
        return 0.0

    intersection = (x2 - x1) * (y2 - y1)

    area1 = (bbox1[2] - bbox1[0]) * (bbox1[3] - bbox1[1])
    area2 = (bbox2[2] - bbox2[0]) * (bbox2[3] - bbox2[1])
    union = area1 + area2 - intersection

    return intersection / union if union > 0 else 0.0


def is_inside(inner: list[int], outer: list[int], margin: int = 10) -> bool:
    """
    Check if inner bbox is inside outer bbox (with margin tolerance).

    Args:
        inner: Inner bbox [x1, y1, x2, y2]
        outer: Outer bbox [x1, y1, x2, y2]
        margin: Tolerance margin in normalized units

    Returns:
        True if inner is contained within outer
    """
    return (
        inner[0] >= outer[0] - margin and
        inner[1] >= outer[1] - margin and
        inner[2] <= outer[2] + margin and
        inner[3] <= outer[3] + margin
    )


def get_relative_position(
    bbox: list[int],
    reference: list[int]
) -> str:
    """
    Get the relative position of bbox with respect to reference.

    Returns one of: "above", "below", "left", "right", "overlap"
    """
    # Centers
    bbox_cx = (bbox[0] + bbox[2]) // 2
    bbox_cy = (bbox[1] + bbox[3]) // 2
    ref_cx = (reference[0] + reference[2]) // 2
    ref_cy = (reference[1] + reference[3]) // 2

    # Check for overlap first
    if calculate_iou_normalized(bbox, reference) > 0:
        return "overlap"

    # Determine primary direction
    dx = bbox_cx - ref_cx
    dy = bbox_cy - ref_cy

    if abs(dy) > abs(dx):
        return "below" if dy > 0 else "above"
    else:
        return "right" if dx > 0 else "left"


def cluster_by_columns(
    bboxes: list[list[int]],
    threshold: int = 100
) -> list[list[int]]:
    """
    Cluster bounding boxes into columns based on x-position.

    Args:
        bboxes: List of [x1, y1, x2, y2] bboxes
        threshold: Maximum x-distance to consider same column

    Returns:
        List of column indices for each bbox
    """
    if not bboxes:
        return []

    # Sort by x center
    centers = [(i, (b[0] + b[2]) // 2) for i, b in enumerate(bboxes)]
    centers.sort(key=lambda x: x[1])

    columns = []
    current_column = 0
    last_x = centers[0][1]
    column_map = {centers[0][0]: 0}

    for i, (idx, x) in enumerate(centers[1:], 1):
        if x - last_x > threshold:
            current_column += 1
        column_map[idx] = current_column
        last_x = x

    return [column_map[i] for i in range(len(bboxes))]


def sort_reading_order(
    bboxes: list[list[int]],
    column_threshold: int = 100,
    line_threshold: int = 30
) -> list[int]:
    """
    Sort bounding boxes in reading order (top-to-bottom, left-to-right within columns).

    Args:
        bboxes: List of [x1, y1, x2, y2] bboxes
        column_threshold: Threshold for column detection
        line_threshold: Threshold for line grouping

    Returns:
        List of indices in reading order
    """
    if not bboxes:
        return []

    # Detect columns
    columns = cluster_by_columns(bboxes, column_threshold)
    max_column = max(columns)

    # Sort within each column by y, then by x
    indexed = [(i, columns[i], bboxes[i]) for i in range(len(bboxes))]

    def sort_key(item):
        idx, col, bbox = item
        # Primary: column, Secondary: y position, Tertiary: x position
        return (col, bbox[1], bbox[0])

    indexed.sort(key=sort_key)

    return [item[0] for item in indexed]
