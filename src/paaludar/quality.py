"""The photo check (L-11): a Lyzr vision agent compares a member's piece with the buyer-approved
sample and lists what looks different. It never passes or fails a piece; the leader decides.

The model writes the differences the leader reads, so they go through the number check (AG-08):
a detail that states a number the order's spec doesn't have is dropped. Photos are uploaded to
Lyzr and stay in its storage, so a leader photographs the piece only, no faces or hands.
"""

from pathlib import Path

from . import lyzr
from .core import guard
from .db import settings

SCHEMA = {
    "type": "object",
    "properties": {
        "differences": {"type": "array", "items": {
            "type": "object", "properties": {"area": {"type": "string"}, "detail": {"type": "string"}},
            "required": ["area", "detail"], "additionalProperties": False}},
        "photo_quality_problem": {"type": "string"},
    },
    "required": ["differences", "photo_quality_problem"],
    "additionalProperties": False,
}

AGENT = lyzr.AgentSpec(
    name="paaludar-quality",
    description="Compares a photo of a finished piece with the buyer-approved sample and lists visible differences.",
    role="You help a self-help group leader in Karnataka, India check pieces stitched by her members against the buyer's approved sample.",
    goal="Point out every visible way the piece differs from the sample, so the leader does not miss a defect.",
    instructions="""You are given two images. The first is the buyer-approved sample. The second is a member's finished piece of the same product. The message may also give the order's specification.

List every visible difference of the piece from the sample: stitching (missing, uneven, loose or skipped stitches, loose threads), seams and edges, handles (missing, crooked, attached differently), print or logo (missing, smudged, misplaced, wrong colour), fabric colour or shade, shape and proportions, folds and finish, stains, holes, tears.

For each difference give area (a few words: "left handle", "print", "bottom seam") and detail (one short plain-English sentence on what differs). Do not use numbers, counts or measurements: say longer, shorter, wider, off-centre, missing, crooked. Do not say whether the piece passes or fails, and do not suggest a price or penalty; the leader decides.

A missing print, handle or part is a difference: list it. If the piece looks the same as the sample, the list is empty, which is a good result. Only report a difference you can clearly see; when unsure, leave it out.

photo_quality_problem is only about the photograph of the piece, never about the piece: say in a few words if it is too dark, blurred or cut off to see the piece properly. If the photo is clear, it is an empty string.""",
    schema_name="PieceCheck",
    schema=SCHEMA,
)

_samples: dict[tuple[str, float], str] = {}  # sample photo (path, mtime) -> Lyzr asset id, uploaded once


class LyzrChecker:
    """Behind production.Checker. If Lyzr can't be reached the photo still goes to the leader, with a note."""

    def __init__(self, agent: lyzr.Lyzr | None = None, agent_id: str | None = None):
        self._agent, self._agent_id = agent, agent_id or settings.lyzr_quality_agent_id
        self.name = f"lyzr:{AGENT.model}"

    def _sample(self, c: lyzr.Lyzr, path: Path) -> str:
        key = (str(path), path.stat().st_mtime)
        if key not in _samples:
            _samples[key] = c.upload_image(path)
        return _samples[key]

    def compare(self, sample: Path, photo: Path, spec: dict) -> list[dict]:
        try:
            c = self._agent or lyzr.client()
            ids = [self._sample(c, sample), c.upload_image(photo)]
            spec_text = "; ".join(f"{k}: {v}" for k, v in spec.items()) or "none given"
            out = c.ask(self._agent_id, f"Order specification: {spec_text}\n\nCompare the piece with the sample.", ids)
        except lyzr.LyzrError as e:
            self.name = "manual"
            return [{"area": "all", "detail": f"The photo check could not run ({e}). Leader to compare with the sample."}]
        flags, dropped = [], 0
        for d in out.get("differences") or []:
            if not isinstance(d, dict) or not d.get("detail"):
                continue
            if guard.unsupported(f"{d.get('area', '')} {d['detail']}", list(spec.values())):
                dropped += 1  # a measurement the model made up; the leader measures
                continue
            flags.append({"area": str(d.get("area") or "piece"), "detail": str(d["detail"])})
        if dropped:
            flags.append({"area": "check", "detail": f"{dropped} more difference(s) gave a measurement and were left out. Measure by hand."})
        problem = str(out.get("photo_quality_problem") or "").strip().rstrip(".")
        if problem and not guard.unsupported(problem, []):
            flags.append({"area": "photo", "detail": f"The photo may hide defects: {problem}. Take it again, piece only, in daylight."})
        return flags or [{"area": "all", "detail": "No visible difference from the sample. Check by hand before passing."}]


def checker():
    from .production import ManualChecker
    return LyzrChecker() if settings.lyzr_quality_agent_id and settings.lyzr_api_key else ManualChecker()
