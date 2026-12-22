"""Write PSFWidget's own answers for the control rules (``tests/data/westgard.json``).

Needs PSFWidget; the hub itself does not. Run it again when PSFWidget changes them::

    python tools/westgard_samples.py tests/data/westgard.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from psfwidget.tracking.control import _from_values
from psfwidget.tracking.westgard import evaluate


def main() -> None:
    """Judge random series, some drifting and some with gaps, and random baselines."""
    rng = np.random.default_rng(11)
    series, baselines = [], []
    for number in range(60):
        size = int(rng.integers(5, 40))
        z = rng.normal(0, 1.2, size) + np.linspace(0, (number % 4) * 0.8, size)
        scores = [None if rng.random() < 0.1 else round(float(v), 3) for v in z]
        found = [sorted(str(rule) for rule in rules) for rules in evaluate(scores)]
        series.append({"z": scores, "rules": found})
    for size in (5, 12, 20):
        values = [round(float(v), 3) for v in rng.normal(100, 5, size)]
        base = _from_values(values, "first_n", 20, "sample")
        assert base is not None
        baselines.append({"values": values, "mean": base.mean, "sd": base.sd})
    data = {"series": series, "baselines": baselines}
    Path(sys.argv[1]).write_text(json.dumps(data) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
