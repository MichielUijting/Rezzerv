"""Strict ordered native checkpoint recording with safe retransmission."""
import math

def classify_checkpoint(data, steps, completed, acknowledged, failed=False):
    if failed or not isinstance(data, dict):
        return "reject", None
    step, width, area = data.get("step"), data.get("width"), data.get("safeArea")
    if not isinstance(step, str) or data.get("native") != "ios":
        return "reject", None
    if type(width) not in (int, float) or not math.isfinite(width) or not 200 <= width <= 720:
        return "reject", None
    if not isinstance(area, dict) or any(type(area.get(k)) not in (int, float) or not math.isfinite(area[k]) or not 0 < area[k] < 200 for k in ("top", "bottom")):
        return "reject", None
    signature = (width, area["top"], area["bottom"])
    if len(completed) < len(steps) and step == steps[len(completed)]:
        return "record", signature
    if completed and step == completed[-1] and acknowledged.get(step) == signature:
        return "duplicate", signature
    return "reject", None
