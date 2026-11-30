"""Automatic recognition of fasteners (screws, nuts, washers, pins ...).

Recognition combines two independent evidences:

* **Name evidence** - component name / part number matched against keyword
  lists in several languages and against ISO / DIN / UNI / ANSI-ASME standard
  designations (e.g. ``ISO 4762``, ``DIN 934``, ``UNI 5931``, ``M6x20``,
  ``1/4-20 UNC``).
* **Geometric evidence** - size, volume, axial symmetry (principal moments of
  inertia), share of cylindrical / conical area, coaxial cylinders, hexagonal
  flats, length/diameter ratio, inner bore, helical (B-spline) thread faces.

The two scores are combined as independent probabilities
``1 - (1 - name) * (1 - geom)``. Every result carries the textual reasons so
that the user can judge before removing anything.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from OCP.BRep import BRep_Tool

from . import occ
from .model import Model, Node
from .properties import principal_axis

CATEGORIES = ["screw", "bolt", "nut", "washer", "rivet", "pin", "spring_pin", "circlip",
              "set_screw", "spacer", "stud", "threaded_insert", "generic"]

KEYWORDS: dict[str, list[str]] = {
    "screw": ["screw", "vite", "viti", "schraube", "vis", "tornillo", "shcs", "bhcs", "fhcs",
              "cap screw", "socket head", "torx", "phillips", "self tapping", "autofilettante",
              "machine screw"],
    "bolt": ["bolt", "bullone", "bulloni", "hex bolt", "carriage bolt", "sechskantschraube",
             "tie rod"],
    "nut": ["nut", "dado", "dadi", "mutter", "ecrou", "écrou", "tuerca", "locknut", "nyloc",
            "autobloccante", "cage nut", "pem nut"],
    "washer": ["washer", "rondella", "rondelle", "scheibe", "arandela", "grower",
               "lock washer", "spring washer", "belleville", "nord-lock"],
    "rivet": ["rivet", "rivetto", "rivetti", "niete", "blind rivet", "pop rivet", "rivet nut"],
    "pin": ["dowel", "pin", "perno", "perni", "stift", "spina cilindrica", "clevis",
            "cylindrical pin", "taper pin"],
    "spring_pin": ["spring pin", "roll pin", "spina", "spine", "spina elastica", "spannstift",
                   "slotted pin", "coiled pin"],
    "circlip": ["circlip", "seeger", "snap ring", "retaining ring", "sicherungsring",
                "anello elastico", "e-clip", "e clip"],
    "set_screw": ["set screw", "grub screw", "grano", "grani", "gewindestift", "setscrew"],
    "spacer": ["spacer", "standoff", "stand-off", "distanziale", "distanziali", "distanzial",
               "abstandsbolzen", "bushing", "boccola", "hex spacer"],
    "stud": ["stud", "prigioniero", "prigionieri", "stehbolzen", "threaded rod",
             "barra filettata", "gewindestange"],
    "threaded_insert": ["insert", "inserto", "inserti", "helicoil", "heli-coil",
                        "threaded insert", "pem", "clinch", "rivnut", "keensert",
                        "gewindeeinsatz"],
    "generic": ["fastener", "fixing", "fissaggio", "hardware", "minuteria", "befestigung"],
}

# Standard designation -> category.  ISO / DIN / UNI / EN / ASME-ANSI.
STANDARDS: dict[str, str] = {
    # screws
    "ISO 4762": "screw", "ISO 7380": "screw", "ISO 10642": "screw", "ISO 7045": "screw",
    "ISO 7046": "screw", "ISO 7047": "screw", "ISO 1207": "screw", "ISO 1580": "screw",
    "ISO 14579": "screw", "ISO 14580": "screw", "ISO 14581": "screw", "ISO 14583": "screw",
    "ISO 2009": "screw", "ISO 2010": "screw", "ISO 7049": "screw", "ISO 7050": "screw",
    "ISO 4017": "screw", "ISO 4018": "screw", "ISO 8676": "screw", "ISO 15071": "screw",
    "DIN 912": "screw", "DIN 7984": "screw", "DIN 7985": "screw", "DIN 965": "screw",
    "DIN 966": "screw", "DIN 7991": "screw", "DIN 84": "screw", "DIN 85": "screw",
    "DIN 933": "screw", "DIN 6912": "screw", "DIN 7380": "screw", "DIN 7981": "screw",
    "DIN 7982": "screw", "DIN 7500": "screw", "DIN 963": "screw", "DIN 964": "screw",
    "UNI 5931": "screw", "UNI 5739": "screw", "UNI 6107": "screw", "UNI 7687": "screw",
    "UNI 7688": "screw", "UNI 6954": "screw", "UNI 5933": "screw",
    "ASME B18.3": "screw", "ANSI B18.3": "screw", "ASME B18.6": "screw", "ANSI B18.6": "screw",
    # bolts
    "ISO 4014": "bolt", "ISO 4016": "bolt", "ISO 8765": "bolt", "DIN 931": "bolt",
    "DIN 960": "bolt", "DIN 603": "bolt", "DIN 601": "bolt", "UNI 5737": "bolt",
    "ASME B18.2.1": "bolt", "ANSI B18.2.1": "bolt", "EN 14399": "bolt", "EN 15048": "bolt",
    # nuts
    "ISO 4032": "nut", "ISO 4033": "nut", "ISO 4035": "nut", "ISO 7040": "nut",
    "ISO 10511": "nut", "ISO 4161": "nut", "ISO 8673": "nut", "ISO 7042": "nut",
    "DIN 934": "nut", "DIN 985": "nut", "DIN 982": "nut", "DIN 439": "nut", "DIN 936": "nut",
    "DIN 6923": "nut", "DIN 1587": "nut", "DIN 917": "nut", "DIN 557": "nut", "DIN 562": "nut",
    "UNI 5588": "nut", "UNI 5589": "nut", "UNI 7473": "nut", "UNI 7474": "nut",
    "ASME B18.2.2": "nut", "ANSI B18.2.2": "nut", "ASME B18.16": "nut",
    # washers
    "ISO 7089": "washer", "ISO 7090": "washer", "ISO 7091": "washer", "ISO 7092": "washer",
    "ISO 7093": "washer", "ISO 7094": "washer", "ISO 10673": "washer",
    "DIN 125": "washer", "DIN 126": "washer", "DIN 127": "washer", "DIN 128": "washer",
    "DIN 433": "washer", "DIN 434": "washer", "DIN 436": "washer", "DIN 440": "washer",
    "DIN 6796": "washer", "DIN 6797": "washer", "DIN 6798": "washer", "DIN 9021": "washer",
    "DIN 25201": "washer", "DIN 137": "washer", "DIN 6340": "washer",
    "UNI 6592": "washer", "UNI 6593": "washer", "UNI 1751": "washer", "UNI 8842": "washer",
    "ASME B18.22.1": "washer", "ANSI B18.22.1": "washer", "ASME B18.21.1": "washer",
    # rivets
    "ISO 15977": "rivet", "ISO 15978": "rivet", "ISO 15979": "rivet", "ISO 15981": "rivet",
    "ISO 15983": "rivet", "ISO 16582": "rivet", "ISO 1051": "rivet", "DIN 7337": "rivet",
    "DIN 660": "rivet", "DIN 661": "rivet", "DIN 662": "rivet", "DIN 6791": "rivet",
    "NAS 1398": "rivet", "MS20470": "rivet", "MS 20470": "rivet", "MS20426": "rivet",
    # pins
    "ISO 2338": "pin", "ISO 8734": "pin", "ISO 8733": "pin", "ISO 2339": "pin",
    "ISO 8735": "pin", "ISO 2341": "pin", "DIN 7": "pin", "DIN 6325": "pin", "DIN 1": "pin",
    "DIN 1444": "pin", "DIN 7979": "pin", "UNI 1707": "pin", "UNI 6364": "pin",
    "ASME B18.8": "pin",
    # spring pins
    "ISO 8752": "spring_pin", "ISO 13337": "spring_pin", "ISO 8750": "spring_pin",
    "ISO 8748": "spring_pin", "DIN 1481": "spring_pin", "DIN 7343": "spring_pin",
    "UNI 6873": "spring_pin", "UNI 6874": "spring_pin",
    # circlips
    "DIN 471": "circlip", "DIN 472": "circlip", "DIN 6799": "circlip", "DIN 983": "circlip",
    "DIN 984": "circlip", "ISO 464": "circlip", "UNI 7435": "circlip", "UNI 7437": "circlip",
    "UNI 7434": "circlip",
    # set screws
    "ISO 4026": "set_screw", "ISO 4027": "set_screw", "ISO 4028": "set_screw",
    "ISO 4029": "set_screw", "ISO 4766": "set_screw", "ISO 7434": "set_screw",
    "ISO 7435": "set_screw", "ISO 7436": "set_screw", "DIN 913": "set_screw",
    "DIN 914": "set_screw", "DIN 915": "set_screw", "DIN 916": "set_screw",
    "DIN 551": "set_screw", "DIN 553": "set_screw", "UNI 5923": "set_screw",
    "UNI 5925": "set_screw", "UNI 5927": "set_screw", "UNI 5929": "set_screw",
    # studs
    "DIN 938": "stud", "DIN 939": "stud", "DIN 940": "stud", "DIN 835": "stud",
    "DIN 975": "stud", "DIN 976": "stud", "UNI 5911": "stud", "UNI 5912": "stud",
    "ISO 898": "stud",
    # inserts
    "DIN 8140": "threaded_insert", "NAS 1130": "threaded_insert", "MS 21209": "threaded_insert",
    "MS21209": "threaded_insert", "DIN 16903": "threaded_insert",
    # spacers
    "DIN 7349": "washer",
}

_STD_RE = re.compile(r"\b(ISO|DIN|UNI|EN|ASME|ANSI|NAS|MS)\s*[-_ ]?\s*(B?\d+(?:\.\d+)*)",
                     re.IGNORECASE)
_METRIC_LEN_RE = re.compile(r"(?<![A-Z0-9])M\s?(\d+(?:[.,]\d+)?)\s*[xX×*]\s*(\d+(?:[.,]\d+)?)")
_METRIC_RE = re.compile(r"(?<![A-Z0-9])M(\d{1,2}(?:[.,]\d)?)(?![0-9A-Z])", re.IGNORECASE)
_IMPERIAL_RE = re.compile(r"(#\d{1,2}\s*-\s*\d{2}|\b\d/\d{1,2}\s*-\s*\d{2}\b|\bUN[CFE]\b|\bUNJ)",
                          re.IGNORECASE)


# ------------------------------------------------------------------ plug-ins
# Extra recognisers (e.g. a machine-learning classifier) can be registered at
# run time. A recogniser receives the part Node and returns None or a tuple
# (category, score 0..1, [reasons]). Its score is combined with the name and
# geometry evidence as an additional independent probability.
_RECOGNIZERS: list = []


def register_recognizer(fn) -> None:
    """Register an additional fastener recogniser (AI / ML hook)."""
    if fn not in _RECOGNIZERS:
        _RECOGNIZERS.append(fn)


def unregister_recognizer(fn) -> None:
    if fn in _RECOGNIZERS:
        _RECOGNIZERS.remove(fn)


@dataclass
class FastenerCandidate:
    uid: str
    name: str
    category: str
    confidence: float
    name_score: float
    geom_score: float
    standard: str = ""
    nominal: str = ""
    reasons: list[str] = field(default_factory=list)
    position: tuple = (0.0, 0.0, 0.0)
    axis: tuple | None = None            # world axis direction (if axisymmetric)
    axis_point: tuple | None = None
    diameter: float = 0.0
    length: float = 0.0
    has_thread_geometry: bool = False
    selected: bool = True

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items()}


@dataclass
class FastenerSettings:
    categories: set = field(default_factory=lambda: set(CATEGORIES))
    use_names: bool = True
    use_geometry: bool = True
    user_keywords: list = field(default_factory=list)   # extra keywords -> generic
    max_size: float = 80.0          # mm, largest OBB dimension of a fastener
    max_volume_fraction: float = 0.02   # of the whole assembly
    min_confidence: float = 0.5
    exclude_protected: bool = True


def name_evidence(name: str, extra_keywords: list[str] | None = None) -> tuple[str, float, str, str, list[str]]:
    """Return (category, score, standard, nominal, reasons) from a component name."""
    reasons: list[str] = []
    up = name.upper()
    category, score, standard, nominal = "", 0.0, "", ""
    for m in _STD_RE.finditer(up):
        org = m.group(1).upper()
        num = m.group(2).upper()
        key = f"{org} {num}"
        if org == "MS":
            key = f"MS{num}"
        cat = STANDARDS.get(key) or STANDARDS.get(f"{org} {num.split('.')[0]}")
        if cat is None and org in ("ASME", "ANSI"):
            for k, v in STANDARDS.items():
                if k.startswith(f"{org} {num}"):
                    cat = v
                    break
        if cat:
            category, score, standard = cat, 0.95, key
            reasons.append(f"standard {key}")
            break
    m = _METRIC_LEN_RE.search(up)
    if m:
        nominal = f"M{m.group(1)}x{m.group(2)}"
        if not category:
            category, score = "screw", 0.7
        reasons.append(f"metric designation {nominal}")
    else:
        m = _METRIC_RE.search(up)
        if m:
            nominal = f"M{m.group(1)}"
            score = max(score, 0.35)
            reasons.append(f"metric size {nominal}")
    if _IMPERIAL_RE.search(name):
        score = max(score, 0.6)
        reasons.append("imperial thread designation")
        if not category:
            category = "screw"
    low = name.lower()
    # longest keyword first so that "set screw" wins over "screw"
    kw_hits = []
    for cat, words in KEYWORDS.items():
        for w in words:
            if len(w) <= 3:
                hit = re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", low) is not None
            else:
                hit = re.search(rf"(?<![a-z]){re.escape(w)}", low) is not None
            if hit:
                kw_hits.append((len(w), cat, w))
    if kw_hits:
        kw_hits.sort(reverse=True)
        _, cat, w = kw_hits[0]
        if not category or score < 0.95:
            if not category or category == "screw" and cat != "screw":
                category = cat
            score = max(score, 0.8)
        reasons.append(f"keyword '{w}'")
    for kw in extra_keywords or []:
        kw = kw.strip().lower()
        if kw and kw in low:
            category = category or "generic"
            score = max(score, 0.95)
            reasons.append(f"user keyword '{kw}'")
    return category, score, standard, nominal, reasons


def geometry_evidence(node: Node, assembly_volume: float, settings: FastenerSettings) -> tuple[str, float, dict, list[str]]:
    """Return (category, score, geometric data, reasons)."""
    shape = node.shape
    pr = node.props()
    reasons: list[str] = []
    data: dict = {}
    if not pr or pr.get("solids", 0) == 0:
        return "", 0.0, data, ["no solid"]
    vol = pr["volume"]
    obb = pr["obb_dims"]
    if obb[0] > settings.max_size:
        return "", 0.0, data, [f"too large ({obb[0]:.1f} mm)"]
    if assembly_volume > 0 and vol / assembly_volume > settings.max_volume_fraction:
        return "", 0.0, data, ["volume share too large"]

    score = 0.15
    reasons.append(f"small part ({obb[0]:.1f} mm)")
    total_area = max(pr["area"], 1e-12)
    sa = pr["surf_area"]
    rev_area = sum(sa.get(k, 0.0) for k in ("cylinder", "cone", "torus", "revolution", "sphere"))
    spline_area = sa.get("bspline", 0.0) + sa.get("bezier", 0.0)
    rev_share = rev_area / total_area
    if rev_share > 0.3:
        score += 0.15
        reasons.append(f"revolved surfaces {rev_share:.0%}")

    try:
        c, axis, axisym, _ = principal_axis(shape)
    except Exception:
        c, axis, axisym = None, None, False

    # collect cylinders and their axes
    cyls = _cyl_faces_with_inner(shape)
    hex_flats = 0
    coaxial = []
    if cyls:
        # reference axis: the cylinder with the largest area
        ref = max(cyls, key=lambda fi: fi["radius"])
        ax_dir = ref["axis_dir"]
        ax_loc = ref["axis_loc"]
        if axis is not None and not occ.parallel(axis, ax_dir, 5):
            # principal axis disagrees: trust the cylinders
            pass
        for fi in cyls:
            if occ.parallel(fi["axis_dir"], ax_dir, 2) and \
                    occ.point_line_distance(fi["axis_loc"], ax_loc, ax_dir) < 0.05 * max(ref["radius"], 0.1):
                coaxial.append(fi)
        axis = ax_dir
        axis_point = ax_loc
        if len(coaxial) == len(cyls):
            score += 0.1
            reasons.append("coaxial cylinders")
    else:
        axis_point = c

    if axis is None:
        return "", min(score, 0.3), data, reasons

    # extent along / across the axis
    pts = [occ._p(occ.static(BRep_Tool, "Pnt")(v)) for v in occ.vertices(shape)]
    if not pts:
        # analytic solids may have few vertices: use the bbox corners
        bb = pr["bbox"]
        pts = [(x, y, z) for x in (bb[0], bb[3]) for y in (bb[1], bb[4]) for z in (bb[2], bb[5])]
    proj = [occ.project_on_axis(p, axis_point, axis) for p in pts]
    L = max(proj) - min(proj) if proj else obb[0]
    radii_out = [fi["radius"] for fi in coaxial if not fi["_inner"]]
    radii_in = [fi["radius"] for fi in coaxial if fi["_inner"]]
    D = 2 * max(radii_out) if radii_out else (obb[1] if len(obb) > 1 else obb[0])
    if L < 1e-9:
        L = obb[-1]
    ld = L / max(D, 1e-9)
    data.update(axis=axis, axis_point=axis_point, length=L, diameter=D, ld=ld,
                inner_radii=radii_in, outer_radii=radii_out)

    # hexagonal flats parallel to the axis (nut / hex head / spacer)
    planes_par = 0
    socket_flats = 0
    for f in occ.faces(shape):
        if occ.surface_type(f) == "plane":
            n = occ.face_info(f)["normal"]
            if abs(occ.vdot(occ.vunit(n), occ.vunit(axis))) < 0.02:
                p, _ = occ.face_sample_point(f)
                radial = occ.vsub(p, axis_point)
                du = occ.vunit(axis)
                radial = occ.vsub(radial, occ.vmul(du, occ.vdot(radial, du)))
                if occ.vdot(radial, n) > 0:
                    planes_par += 1       # outward flat (hex head / nut)
                else:
                    socket_flats += 1     # inner flat (hex socket)
    hex_flats = planes_par
    data["flats"] = hex_flats
    if socket_flats >= 6:
        reasons.append("hex socket")
        score += 0.05

    thread = spline_area / total_area > 0.15 and rev_share + spline_area / total_area > 0.6
    if thread:
        reasons.append("helical/spline thread faces")
        score += 0.1
    data["thread"] = thread

    has_bore = bool(radii_in)
    distinct_r = sorted({round(r, 3) for r in radii_out})
    cat = ""
    if axisym or (coaxial and len(coaxial) == len(cyls)):
        score += 0.15
        reasons.append("axisymmetric")
    if has_bore:
        r_in = max(radii_in)
        if hex_flats >= 6 and ld < 1.2:
            cat, score = "nut", score + 0.35
            reasons.append("hexagonal prism with bore")
        elif ld < 0.3 and not hex_flats:
            if pr["faces"] <= 6:
                cat, score = "washer", score + 0.35
                reasons.append("thin ring")
            else:
                cat, score = "washer", score + 0.2
                reasons.append("thin ring-like part")
        elif hex_flats >= 6:
            cat, score = "spacer", score + 0.25
            reasons.append("hex standoff with bore")
        elif ld >= 0.3 and len(distinct_r) == 1:
            if r_in / max(D / 2, 1e-9) > 0.8 and ld > 1.0:
                cat, score = "spring_pin", score + 0.15
                reasons.append("thin-walled tube")
            else:
                cat, score = "spacer", score + 0.25
                reasons.append("tube / spacer")
        elif ld >= 0.3:
            cat, score = "threaded_insert", score + 0.1
            reasons.append("stepped bushing")
    else:
        if len(distinct_r) >= 2 and ld > 1.0:
            # head + shank
            head_r, shank_r = distinct_r[-1], distinct_r[0]
            if head_r / max(shank_r, 1e-9) > 1.25:
                cat = "screw"
                score += 0.3
                reasons.append("head + shank")
                if hex_flats >= 6:
                    cat = "bolt"
                    reasons.append("hex head")
        elif len(distinct_r) >= 2 and hex_flats >= 6:
            cat, score = "bolt", score + 0.3
            reasons.append("hex head + shank")
        elif len(distinct_r) == 1 and ld > 1.5:
            if thread:
                cat, score = "stud", score + 0.25
                reasons.append("threaded rod")
            else:
                cat, score = "pin", score + 0.25
                reasons.append("plain cylinder (pin)")
        elif len(distinct_r) <= 1 and ld <= 1.5 and hex_flats == 0 and thread:
            cat, score = "set_screw", score + 0.2
            reasons.append("short threaded cylinder")
        elif not cyls and ld < 0.25 and pr["faces"] > 6:
            cat, score = "circlip", score + 0.1
            reasons.append("thin flat ring segment")
    if cat == "" and (pr["surf_count"].get("torus", 0) or pr["surf_count"].get("sphere", 0)) \
            and len(distinct_r) >= 1 and ld > 0.8 and not has_bore:
        cat, score = "rivet", score + 0.2
        reasons.append("domed head")
    if not cat:
        score = min(score, 0.35)
        cat = "generic" if score >= 0.3 else ""
    return cat, min(score, 0.85), data, reasons


def _cyl_faces_with_inner(shape):
    out = []
    for f in occ.faces(shape):
        if occ.surface_type(f) != "cylinder":
            continue
        fi = occ.face_info(f)
        p, n = occ.face_sample_point(f)
        if n is not None:
            to_axis = occ.vsub(fi["axis_loc"], p)
            # remove axial component
            d = occ.vunit(fi["axis_dir"])
            to_axis = occ.vsub(to_axis, occ.vmul(d, occ.vdot(to_axis, d)))
            fi["_inner"] = occ.vdot(n, to_axis) > 0
        else:
            fi["_inner"] = False
        out.append(fi)
    return out


def recognize(model: Model, settings: FastenerSettings | None = None, progress=None) -> list[FastenerCandidate]:
    settings = settings or FastenerSettings()
    parts = model.parts()
    total_vol = sum(p.props().get("volume", 0.0) for p in parts)
    out: list[FastenerCandidate] = []
    cache: dict[str, tuple] = {}
    for i, node in enumerate(parts):
        if progress and i % 5 == 0:
            progress(i / max(1, len(parts)), node.name)
        if settings.exclude_protected and node.is_effectively_protected():
            continue
        n_cat, n_score, std, nominal, n_reasons = ("", 0.0, "", "", [])
        if settings.use_names:
            n_cat, n_score, std, nominal, n_reasons = name_evidence(node.name, settings.user_keywords)
            if not n_cat and node.parent is not None and node.parent.kind == "assembly" \
                    and node.metadata.get("body_index"):
                n_cat, n_score, std, nominal, n_reasons = name_evidence(node.parent.name,
                                                                        settings.user_keywords)
        g_cat, g_score, gdata, g_reasons = ("", 0.0, {}, [])
        if settings.use_geometry:
            key = node.prototype or node.uid
            if key not in cache:
                cache[key] = _geometry_with_bores(node, total_vol, settings)
            g_cat, g_score, gdata, g_reasons = cache[key]
        x_cat, x_score, x_reasons = "", 0.0, []
        for rec in _RECOGNIZERS:
            try:
                r = rec(node)
            except Exception:
                r = None
            if r and r[1] > x_score:
                x_cat, x_score, x_reasons = r[0], float(r[1]), list(r[2]) if len(r) > 2 else []
        if not n_cat and not g_cat and not x_cat:
            continue
        conf = 1 - (1 - n_score) * (1 - g_score) * (1 - x_score)
        cat = n_cat or x_cat or g_cat
        g_reasons = g_reasons + x_reasons
        if n_cat and g_cat and n_cat != g_cat and n_score < 0.9:
            # disagreement lowers the confidence
            conf *= 0.85
        if n_cat and not g_cat and settings.use_geometry and g_reasons and "too large" in g_reasons[0]:
            conf *= 0.6   # named like a fastener but far too big
        if cat not in settings.categories:
            continue
        if conf < settings.min_confidence:
            continue
        wt = node.world_trsf()
        bb = occ.bbox(node.world_shape())
        pos = ((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, (bb[2] + bb[5]) / 2) if bb else (0, 0, 0)
        axis = gdata.get("axis")
        ap = gdata.get("axis_point")
        out.append(FastenerCandidate(
            uid=node.uid, name=node.name, category=cat, confidence=round(conf, 3),
            name_score=round(n_score, 3), geom_score=round(g_score, 3), standard=std,
            nominal=nominal, reasons=n_reasons + g_reasons, position=pos,
            axis=occ.transform_dir(wt, axis) if axis else None,
            axis_point=occ.transform_point(wt, ap) if ap else None,
            diameter=gdata.get("diameter", 0.0), length=gdata.get("length", 0.0),
            has_thread_geometry=bool(gdata.get("thread"))))
    out.sort(key=lambda c: (-c.confidence, c.name))
    return out


def _geometry_with_bores(node, total_vol, settings):
    return geometry_evidence(node, total_vol, settings)


def fastener_world_axis(model: Model, uid: str):
    """Axis (point, direction) and extent of a part in world coordinates."""
    node = model.find(uid)
    if node is None or node.shape is None:
        return None
    try:
        g = _geometry_with_bores(node, 0.0, FastenerSettings(max_size=1e9, max_volume_fraction=1.0))
        data = g[2]
    except Exception:
        data = {}
    wt = node.world_trsf()
    if not data.get("axis"):
        c, d, _, _ = principal_axis(node.shape)
        data = {"axis": d, "axis_point": c, "diameter": node.props().get("diameter", 0.0)}
    return {
        "point": occ.transform_point(wt, data["axis_point"]),
        "dir": occ.vunit(occ.transform_dir(wt, data["axis"])),
        "diameter": data.get("diameter", 0.0),
        "bbox": occ.bbox(node.world_shape()),
    }
