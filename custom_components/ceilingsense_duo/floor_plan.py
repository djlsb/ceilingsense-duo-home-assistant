"""Private, revision-checked storage for one radar map background."""

import base64
import binascii
import json
import os
import secrets
import tempfile
from math import hypot, isfinite
from pathlib import Path
from threading import Lock

MAX_IMAGE_LENGTH = 700_000
MAX_REQUEST_LENGTH = MAX_IMAGE_LENGTH + 1_024
IMAGE_PREFIX = "data:image/jpeg;base64,"


def jpeg_dimensions(image):
    """Read the size of a baseline or progressive JPEG before its scan data."""
    offset = 2
    while offset + 9 <= len(image) and image[offset] == 255:
        marker = image[offset + 1]
        if marker == 255:
            offset += 1
            continue
        length = int.from_bytes(image[offset + 2:offset + 4], "big")
        if length < 2 or offset + 2 + length > len(image) or marker == 218:
            break
        if marker in (192, 193, 194) and length >= 8:
            height = int.from_bytes(image[offset + 5:offset + 7], "big")
            width = int.from_bytes(image[offset + 7:offset + 9], "big")
            return width, height
        offset += 2 + length
    return None


def coordinate(value, minimum, maximum):
    return (
        type(value) in (int, float)
        and minimum <= value <= maximum
        and isfinite(value)
    )


def point(value, x_min, x_max, y_min, y_max):
    return (
        isinstance(value, list)
        and len(value) == 2
        and coordinate(value[0], x_min, x_max)
        and coordinate(value[1], y_min, y_max)
    )


def triangle_edges(points):
    return [
        hypot(points[left][0] - points[right][0], points[left][1] - points[right][1])
        for left, right in ((0, 1), (0, 2), (1, 2))
    ]


def spread(points, minimum):
    edges = triangle_edges(points)
    (x, y), (x2, y2), (x3, y3) = points
    area = abs((x2 - x) * (y3 - y) - (y2 - y) * (x3 - x))
    return min(edges) >= minimum and area >= 0.25 * edges[0] * edges[1]


def validate_landmarks(alignment, width, height, min_y):
    if not isinstance(alignment, dict):
        raise ValueError("Pair three points on the plan with radar readings.")
    marks, radar = alignment.get("points"), alignment.get("radar")
    if (
        not isinstance(marks, list)
        or len(marks) != 3
        or not all(point(p, 0, width, 0, height) for p in marks)
        or not spread(marks, 5)
    ):
        raise ValueError("Choose three plan marks that form a triangle.")
    if (
        not isinstance(radar, list)
        or len(radar) != 3
        or not all(point(p, -6000, 6000, min_y, 6000) for p in radar)
        or not spread(radar, 500)
    ):
        raise ValueError("Use three radar positions at least 0.5 m apart that form a triangle.")
    scales = [measured / pixels for measured, pixels in zip(triangle_edges(radar), triangle_edges(marks))]
    if max(scales) > 2 * min(scales):
        raise ValueError("Radar spacing and floor-plan spacing disagree. Check which reading belongs to each mark.")
    return {"points": marks, "radar": radar}


def validate_zone_alignment(alignment, width, height, min_y):
    if not isinstance(alignment, dict):
        raise ValueError("Choose an existing detection zone.")
    points, rect, zone_id = (alignment.get(key) for key in ("points", "rect", "zone_id"))
    if not isinstance(points, list) or len(points) != 3 or not all(
        point(p, 0, width, 0, height) for p in points
    ):
        raise ValueError("Mark three corresponding corners on the floor plan.")
    (x, y), (x2, y2), (x3, y3) = points
    ax, ay, bx, by = x2 - x, y2 - y, x3 - x, y3 - y
    a, b = hypot(ax, ay), hypot(bx, by)
    if min(a, b) < 5 or abs(ax * by - ay * bx) < 0.25 * a * b:
        raise ValueError("Use three distinct corners, with the third across from the first edge.")
    if (
        not isinstance(rect, list)
        or len(rect) != 4
        or not point(rect[:2], -6000, 6000, min_y, 6000)
        or not point(rect[2:], -6000, 6000, min_y, 6000)
        or rect[0] >= rect[2]
        or rect[1] >= rect[3]
        or not isinstance(zone_id, str)
        or not 1 <= len(zone_id) <= 64
    ):
        raise ValueError("Choose a detection zone with four valid edges.")
    return {"points": points, "rect": rect, "zone_id": zone_id}


def validate(plan, min_y):
    if not isinstance(plan, dict):
        raise ValueError("Choose a floor plan and set its alignment.")
    image = plan.get("image")
    if (
        not isinstance(image, str)
        or len(image) > MAX_IMAGE_LENGTH
        or not image.startswith(IMAGE_PREFIX)
    ):
        raise ValueError("Choose a smaller floor plan image.")
    try:
        pixels = base64.b64decode(image[len(IMAGE_PREFIX):], validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("The floor plan image is invalid.") from exc
    if not pixels.startswith(b"\xff\xd8\xff") or not pixels.endswith(b"\xff\xd9"):
        raise ValueError("The floor plan image is invalid.")

    width, height = plan.get("width"), plan.get("height")
    if (
        any(type(size) is not int or not 1 <= size <= 1800 for size in (width, height))
        or jpeg_dimensions(pixels) != (width, height)
    ):
        raise ValueError("The floor plan dimensions are invalid.")
    if "zone_alignment" in plan:
        alignment = validate_zone_alignment(plan["zone_alignment"], width, height, min_y)
        return dict(image=image, width=width, height=height, zone_alignment=alignment)
    if "landmark_alignment" in plan:
        alignment = validate_landmarks(plan["landmark_alignment"], width, height, min_y)
        return dict(image=image, width=width, height=height, landmark_alignment=alignment)
    sensor, landmark, radar = (plan.get(key) for key in ("sensor", "landmark", "radar"))
    if any(not point(p, 0, width, 0, height) for p in (sensor, landmark)):
        raise ValueError("Mark the sensor and landmark on the image.")
    if hypot(landmark[0] - sensor[0], landmark[1] - sensor[1]) < 5:
        raise ValueError("Choose a landmark farther from the sensor on the image.")
    if not point(radar, -6000, 6000, min_y, 6000) or hypot(*radar) < 250:
        raise ValueError("Choose a radar landmark at least 0.25 m from the sensor.")
    return dict(image=image, width=width, height=height, sensor=sensor, landmark=landmark, radar=radar)


class FloorPlan:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = Lock()

    def read(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"revision": "", "plan": None}

    def change(self, data, min_y=0):
        with self.lock:
            previous = self.read()
            if data.get("revision") != previous["revision"]:
                raise ValueError("The floor plan changed on another screen. Reload before saving.")
            if "plan" not in data:
                raise ValueError("Choose a floor plan or explicitly remove it.")
            plan = data["plan"]
            if plan is not None:
                plan = validate(plan, min_y)
            result = {"revision": secrets.token_hex(8), "plan": plan}
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent, delete=False
            ) as output:
                temporary = Path(output.name)
                try:
                    json.dump(result, output, separators=(",", ":"))
                    output.flush()
                    os.fsync(output.fileno())
                    temporary.replace(self.path)
                finally:
                    temporary.unlink(missing_ok=True)
            return result
