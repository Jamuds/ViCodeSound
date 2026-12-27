"""Visual scenes: catalog, selection and navigation.

The user can enable only the scenes they want (web panel) and the program
—autopilot, crossfader, keys and `,`/`.`— cycles only through those. That way
a mode the user does not like for a given session never hits the screen.
"""

NAMES = [
    "Rings",
    "Radial Bars",
    "Kaleidoscope",
    "3D Grid",
    "Metaballs",
    "Tunnel",
    "Lasers",
    "Particles",
    "Organic",
    "Polygons",
]


def normalize(values, total=None):
    """List of valid indices, deduplicated and sorted. Falls back to all when empty."""
    total = len(NAMES) if total is None else int(total)
    out = []
    for value in values or []:
        try:
            index = int(value)
        except (TypeError, ValueError):
            continue
        if 0 <= index < total and index not in out:
            out.append(index)
    return sorted(out) or list(range(total))


def pick(target, enabled):
    """Closest enabled scene to `target` (itself when enabled)."""
    enabled = sorted(enabled) or list(range(len(NAMES)))
    if target in enabled:
        return target
    return min(enabled, key=lambda mode: min((mode - target) % len(NAMES), (target - mode) % len(NAMES)))


def next_from(current, enabled, step=1):
    """Next (or previous) enabled scene, wrapping around at the end."""
    enabled = sorted(enabled) or list(range(len(NAMES)))
    if current in enabled:
        index = enabled.index(current)
    else:
        index = min(range(len(enabled)), key=lambda i: (enabled[i] - current) % len(NAMES))
    return enabled[(index + step) % len(enabled)]


def label(index):
    return NAMES[index % len(NAMES)]
