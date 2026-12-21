"""Small, fictional science corpus for a reproducible dashboard demonstration."""

from dataclasses import asdict
from datetime import date

from .data import Record, build_snapshot

END = date(2026, 1, 14)
CUTOFF = "2026-01-15T00:00:00+00:00"


def demo_snapshot():
    batches = []
    for source, field, rising, falling, stable in (
        ("arxiv", "materials-science", "Solid-state battery", "Graphene waveguide",
         "Quasiparticle lattice"),
        ("openalex", "environmental-science", "Methane satellite", "Estuary runoff",
         "Wetland monitoring"),
    ):
        records = []
        for day in range(1, 15):
            terms = (stable, stable, rising if day >= 8 else falling, "Isotope tracer" if day == 14 else "Reference calibration")
            for index, term in enumerate(terms):
                identifier = f"demo-{source}-{day:02d}-{index}"
                records.append(asdict(Record(
                    source, identifier, f"{term} — measurement {day}",
                    "", field, field, "synthetic", f"2026-01-{day:02d}", "synthetic",
                    "day", None,
                )))
        batches.append({"source": source, "start": "2026-01-01", "end": str(END),
                        "observed_at": CUTOFF, "status": "complete", "records": records})
    return build_snapshot(batches, END, CUTOFF)
