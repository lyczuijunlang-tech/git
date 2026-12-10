import csv
import json
import math
import re
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIG8 = "fig8a_time_wcrb.csv"
FIG7 = "fig7_multi_scenario_ao_trace.csv"
A, B = "ttc_total_wcrb", "no_ttc_total_wcrb"


def pdf_title(reader):
    meta = reader.metadata
    value = " ".join(str(meta.title or "").split()) if meta else ""
    return value[:500] if value.casefold() not in {"untitled","unknown","microsoft word"} else ""


def tokens(text):
    parts = set(re.findall(r"[a-z0-9]+", text.casefold()))
    for segment in re.findall(r"[\u3400-\u9fff]+", text):
        parts.update(segment[i:i+2] for i in range(len(segment)-1))
    return parts


def rank(query, cards, limit=5):
    wanted = tokens(query)
    indexed = [(card, tokens(card["title"] + " " + " ".join(card["fields"].values()))) for card in cards]
    weights = {
        term: math.log1p(len(cards) / (1 + sum(term in terms for _, terms in indexed)))
        for term in wanted
    }
    scored = [(sum(weights[t] for t in sorted(wanted & terms)), card) for card, terms in indexed]
    scored.sort(key=lambda item: (-item[0], item[1]["id"]))
    return [card for score, card in scored[:limit] if score > 0]


def load_cards(directory=None):
    cards = json.loads((ROOT / "cards.json").read_text(encoding="utf-8"))
    if directory is None:
        return cards
    if not directory.is_dir():
        raise ValueError(f"PDF directory does not exist: {directory}")
    from pypdf import PdfReader

    for file_number, pdf in enumerate(sorted(directory.glob("*.pdf")), 1):
        reader = PdfReader(pdf)
        for page_number, page in enumerate(reader.pages, 1):
            content = " ".join((page.extract_text() or "").split())
            for chunk_number, start in enumerate(range(0, len(content), 1600), 1):
                cards.append({
                    "id": f"pdf-{file_number}-p{page_number}-{chunk_number}",
                    "kind": "local_pdf", "title": pdf.stem,
                    "source": f"{pdf.name}#page={page_number}",
                    "scope": "本地 PDF 文本，定位为物理页码",
                    "fields": {"段落": content[max(0, start-160):start+1600]},
                })
    return cards


def audit_fig8(results, start=0, end=None):
    if end is not None and end < start:
        raise ValueError("End cycle must be at or after start cycle")
    with (results / FIG8).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not {"cycle_index", "time_s", A, B}.issubset(reader.fieldnames or []):
            raise ValueError("Unexpected Fig. 8(a) CSV columns")
        parsed = []
        for line, row in enumerate(reader, 2):
            cycle = int(row["cycle_index"])
            values = tuple(float(row[k]) for k in ("time_s", A, B))
            if not all(math.isfinite(v) and v >= 0 for v in values):
                raise ValueError(f"Invalid measurement at CSV line {line}")
            parsed.append((cycle, line, *values))
    if not parsed or [row[0] for row in parsed] != list(range(len(parsed))):
        raise ValueError("Expected a contiguous, zero-based cycle index")
    end = len(parsed)-1 if end is None else end
    if start < 0 or end >= len(parsed):
        raise ValueError(f"Cycle range must fall within 0..{len(parsed)-1}")
    rows = parsed[start:end+1]
    ttc, reference = (statistics.mean(row[column] for row in rows) for column in (3, 4))
    return {
        "source": FIG8, "csv_lines": [rows[0][1], rows[-1][1]],
        "cycles": len(rows), "cycle_range": [start, end],
        "time_s": [rows[0][2], rows[-1][2]], "mean_ttc_wcrb": ttc,
        "mean_no_ttc_wcrb": reference,
        "relative_reduction_pct": 100 * (reference-ttc)/reference if reference else None,
        "paired_cycles_ttc_lower": sum(row[3] < row[4] for row in rows),
    }


def audit_fig7(results):
    groups = {}
    with (results / FIG7).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        required = {"scenario", "cycle_index", "ao_iteration", "total_wcrb", "Ts_ms", "Ps_dbm"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError("Unexpected Fig. 7 CSV columns")
        for line, row in enumerate(reader, 2):
            groups.setdefault(row["scenario"], []).append((line, row))
    if not groups:
        raise ValueError("Empty Fig. 7 CSV")
    scenarios = []
    for name, entries in sorted(groups.items()):
        entries.sort(key=lambda entry: int(entry[1]["ao_iteration"]))
        iterations = [int(row["ao_iteration"]) for _, row in entries]
        cycles = {int(row["cycle_index"]) for _, row in entries}
        values = [float(row["total_wcrb"]) for _, row in entries]
        if iterations != list(range(len(entries))) or len(cycles) != 1:
            raise ValueError(f"Inconsistent AO sequence for {name}")
        if not all(math.isfinite(value) and value >= 0 for value in values):
            raise ValueError(f"Invalid wCRB in {name}")
        line, last = entries[-1]
        scenarios.append({
            "scenario": name, "snapshot_cycle": next(iter(cycles)), "ao_steps": iterations[-1],
            "initial_wcrb": values[0], "final_wcrb": values[-1],
            "increases_above_1e-12": sum(b-a > 1e-12 for a, b in zip(values, values[1:])),
            "final_Ts_ms": float(last["Ts_ms"]), "final_Ps_dbm": float(last["Ps_dbm"]),
            "csv_start_line": entries[0][0], "csv_final_line": line,
        })
    return {"source": FIG7, "scenarios": scenarios,
            "interpretation": "记录到的 AO 轨迹可用于检查数值单调性。全局最优性需独立证明。"}

