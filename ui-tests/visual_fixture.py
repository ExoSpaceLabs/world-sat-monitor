"""Test-only browser draw probe and independent screenshot pixel predicates.

No production camera, renderer, or API hooks are needed. The draw probe suppresses
only identified WebGL programs, after their normal renderer state has been set.
"""
from io import BytesIO
import math
from PIL import Image

DRAW_PROBE = """
(() => {
  const proto = WebGL2RenderingContext.prototype;
  const link = proto.linkProgram, draw = proto.drawArrays;
  const kinds = new WeakMap();
  const probe = window.__worldsatVisualProbe = {
    suppressed: false, attempted: {contact: 0, track: 0}, skipped: {contact: 0, track: 0}
  };
  proto.linkProgram = function(program) {
    link.call(this, program);
    const source = (this.getAttachedShaders(program) || [])
      .map(shader => this.getShaderSource(shader) || "").join("\\n");
    if (source.includes("u_contact_globe_matrix")) kinds.set(program, "contact");
    else if (source.includes("u_depth_aware") && source.includes("u_dash_period")) kinds.set(program, "track");
  };
  proto.drawArrays = function(...args) {
    const kind = kinds.get(this.getParameter(this.CURRENT_PROGRAM));
    if (kind) {
      probe.attempted[kind]++;
      if (probe.suppressed) { probe.skipped[kind]++; return; }
    }
    return draw.apply(this, args);
  };
})();
"""

def centre(box):
    return (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def colour_pixels(png, kind, bounds=None):
    """Classify strongly coloured line pixels, not renderer telemetry."""
    image = Image.open(BytesIO(png)).convert("RGB")
    if bounds is None:
        bounds = (0, 0, image.width, image.height)
    x0, y0, x1, y1 = bounds
    x0, y0 = max(0, int(x0)), max(0, int(y0))
    x1, y1 = min(image.width, math.ceil(x1)), min(image.height, math.ceil(y1))
    if x1 <= x0 or y1 <= y0:
        return set()
    crop = image.crop((x0, y0, x1, y1))
    out = set()
    for i, (r, g, b) in enumerate(crop.getdata()):
        # Synthetic contacts are amber, while history/prediction are green/cyan.
        matched = (r >= 145 and r-g >= 24 and g-b >= 45) if kind == "contact" else (
            g >= 100 and g-r >= 32 and b-r >= 18)
        if matched:
            out.add((x0 + i % crop.width, y0 + i // crop.width))
    return out


def _near(pixels, point, radius):
    return any(math.hypot(x-point[0], y-point[1]) <= radius for x,y in pixels)


def require_contact_pixels(pixels, station, satellite):
    """A continuous visible link must pass near sampled interior locations.

    Nadir's short great-circle arc can depart slightly from a screen chord;
    the fixture is deliberately short enough for a 9 px corridor.
    """
    assert math.dist(station, satellite) > 30, "Visual fixture endpoints too close"
    assert len(pixels) >= 20, "Contact has no substantial amber pixel coverage"
    for t in (0.15, 0.35, 0.55, 0.75, 0.9):
        point = tuple(a + t*(b-a) for a,b in zip(station, satellite))
        assert _near(pixels, point, 9), f"Contact pixels missing near fraction {t}: {point}"


def require_track_pixels(pixels, satellite):
    assert len(pixels) >= 30, "Orbit/ground track has no substantial coloured pixel coverage"
    assert _near(pixels, satellite, 9), "Orbit/ground track does not reach the rendered marker"
