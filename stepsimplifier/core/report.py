"""Before / after comparison and change reports (JSON, CSV, HTML; PDF is
rendered from the HTML by the GUI through Qt)."""
from __future__ import annotations

import csv
import html
import json
import os
import tempfile
import time
from typing import Optional

from .. import __version__, AUTHOR, APP_NAME


def comparison(session, estimate_file_size: bool = False, validation: Optional[list] = None) -> dict:
    a = session.original_counts
    b = session.model.counts()
    t = session.totals()
    orig_size = session.original.metadata.get("file_size") or 0
    final_size = None
    if estimate_file_size:
        from .io_cad import export_step
        fd, tmp = tempfile.mkstemp(suffix=".step")
        os.close(fd)
        try:
            export_step(session.model, tmp, "AP242")
            final_size = os.path.getsize(tmp)
        except Exception:
            final_size = None
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass

    def pct(x0, x1):
        return 100.0 * (x0 - x1) / x0 if x0 else 0.0

    errors = [v.as_dict() for v in (validation or []) if not v.ok]
    return {
        "app": f"{APP_NAME} {__version__} - {AUTHOR}",
        "date": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": session.original.source_path,
        "components_initial": a["components"], "components_final": b["components"],
        "components_removed": t.get("components_removed", 0),
        "holes_closed": t.get("holes_closed", 0), "holes_failed": t.get("holes_failed", 0),
        "features_removed": t.get("features_removed", 0),
        "primitives_replaced": t.get("primitives_replaced", 0),
        "faces_initial": a["faces"], "faces_final": b["faces"],
        "faces_removed": a["faces"] - b["faces"],
        "edges_initial": a["edges"], "edges_final": b["edges"],
        "edges_removed": a["edges"] - b["edges"],
        "volume_initial": a["volume"], "volume_final": b["volume"],
        "area_initial": a["area"], "area_final": b["area"],
        "file_size_initial": orig_size, "file_size_final": final_size,
        "simplification_percent": pct(a["faces"], b["faces"]),
        "processing_time_s": session.processing_time,
        "rollbacks": t.get("rollbacks", 0),
        "residual_errors": errors,
        "operations": [{"label": r.label, "stats": r.stats, "messages": r.messages,
                        "warnings": r.warnings, "rolled_back": r.rolled_back,
                        "duration_s": round(r.duration, 3)} for r in session.log],
    }


def to_json(rep: dict, path: str) -> str:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2, default=str)
    return path


def to_csv(rep: dict, path: str) -> str:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["key", "value"])
        for k, v in rep.items():
            if isinstance(v, (list, dict)):
                continue
            w.writerow([k, v])
        w.writerow([])
        w.writerow(["operation", "duration_s", "stats", "messages", "warnings", "rolled_back"])
        for op in rep["operations"]:
            w.writerow([op["label"], op["duration_s"], json.dumps(op["stats"]),
                        " | ".join(op["messages"]), " | ".join(op["warnings"]),
                        " | ".join(op["rolled_back"])])
        if rep["residual_errors"]:
            w.writerow([])
            w.writerow(["part", "issues"])
            for e in rep["residual_errors"]:
                w.writerow([e["name"], ", ".join(e["issues"])])
    return path


def _fmt(v):
    if isinstance(v, float):
        return f"{v:,.3f}"
    if v is None:
        return "-"
    return html.escape(str(v))


def to_html(rep: dict, labels: Optional[dict] = None) -> str:
    L = labels or {}

    def lab(k):
        return html.escape(L.get(k, k.replace("_", " ")))
    rows = [
        ("components", rep["components_initial"], rep["components_final"]),
        ("faces", rep["faces_initial"], rep["faces_final"]),
        ("edges", rep["edges_initial"], rep["edges_final"]),
        ("volume", rep["volume_initial"], rep["volume_final"]),
        ("area", rep["area_initial"], rep["area_final"]),
        ("file_size", rep["file_size_initial"], rep["file_size_final"]),
    ]
    h = [f"<h1>{html.escape(L.get('report_title', 'Simplification report'))}</h1>",
         f"<p>{_fmt(rep['app'])}<br>{_fmt(rep['date'])}<br>{_fmt(rep['source'])}</p>",
         "<table border='1' cellspacing='0' cellpadding='4'>",
         f"<tr><th></th><th>{lab('initial')}</th><th>{lab('final')}</th></tr>"]
    for k, a, b in rows:
        h.append(f"<tr><td>{lab(k)}</td><td align='right'>{_fmt(a)}</td>"
                 f"<td align='right'>{_fmt(b)}</td></tr>")
    h.append("</table><br><table border='1' cellspacing='0' cellpadding='4'>")
    for k in ("components_removed", "holes_closed", "holes_failed", "features_removed",
              "primitives_replaced", "faces_removed", "edges_removed", "simplification_percent",
              "processing_time_s", "rollbacks"):
        h.append(f"<tr><td>{lab(k)}</td><td align='right'>{_fmt(rep[k])}</td></tr>")
    h.append("</table>")
    h.append(f"<h2>{lab('operations')}</h2><ol>")
    for op in rep["operations"]:
        st = ", ".join(f"{k}={v}" for k, v in op["stats"].items() if v)
        h.append(f"<li><b>{_fmt(op['label'])}</b> ({op['duration_s']} s) {html.escape(st)}")
        for m in op["messages"][:50]:
            h.append(f"<br>&nbsp;&nbsp;{_fmt(m)}")
        for m in op["warnings"][:50]:
            h.append(f"<br>&nbsp;&nbsp;<font color='#b36b00'>{_fmt(m)}</font>")
        for m in op["rolled_back"]:
            h.append(f"<br>&nbsp;&nbsp;<font color='#b00000'>rollback: {_fmt(m)}</font>")
        h.append("</li>")
    h.append("</ol>")
    if rep["residual_errors"]:
        h.append(f"<h2>{lab('residual_errors')}</h2><ul>")
        for e in rep["residual_errors"]:
            h.append(f"<li>{_fmt(e['name'])}: {_fmt(', '.join(e['issues']))}</li>")
        h.append("</ul>")
    return "<html><body style='font-family:sans-serif'>" + "\n".join(h) + "</body></html>"


def to_html_file(rep: dict, path: str, labels: Optional[dict] = None) -> str:
    with open(path, "w", encoding="utf-8") as f:
        f.write(to_html(rep, labels))
    return path
