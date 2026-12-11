"""Escenas visuales: catálogo, selección y navegación.

El usuario puede habilitar solo las escenas que quiera (panel web) y el programa
—autopilot, crossfader, teclas y `,`/`.`— recorre únicamente esas. Así no entra
en pantalla un modo que no le gusta para esa sesión.
"""

NAMES = [
    "Anillos",
    "Barras radiales",
    "Caleidoscopio",
    "Grid 3D",
    "Metaballs",
    "Túnel",
    "Láseres",
    "Partículas",
    "Orgánico",
    "Polígonos",
]


def normalize(values, total=None):
    """Lista de índices válidos, sin duplicados y ordenada. Si queda vacía, todas."""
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
    """La escena habilitada más cercana a `target` (si está habilitada, ella misma)."""
    enabled = sorted(enabled) or list(range(len(NAMES)))
    if target in enabled:
        return target
    return min(enabled, key=lambda mode: min((mode - target) % len(NAMES), (target - mode) % len(NAMES)))


def next_from(current, enabled, step=1):
    """Siguiente (o anterior) escena habilitada, dando la vuelta al final."""
    enabled = sorted(enabled) or list(range(len(NAMES)))
    if current in enabled:
        index = enabled.index(current)
    else:
        index = min(range(len(enabled)), key=lambda i: (enabled[i] - current) % len(NAMES))
    return enabled[(index + step) % len(enabled)]


def label(index):
    return NAMES[index % len(NAMES)]
