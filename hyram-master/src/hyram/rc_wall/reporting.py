"""Read-only M5/M6 reporting: never alter a solver or infer missing events."""
import math


def cracking_threshold_summary(m5, m6):
    """Compare every signed section curvature with its own branch threshold.

    A missing branch, malformed history, or unfinished response cannot prove
    absence of cracking. This is a model threshold, not an observed crack width.
    """
    unavailable = dict(status="UNAVAILABLE", threshold_reached=None,
                       first_time_s=None, section_z_m=None,
                       maximum_utilization=None,
                       scope="SIGNED_SECTION_CURVATURE_CRACK_INITIATION")
    if (m5 is None or m6 is None or getattr(m5, "status", None) != "OK"
            or getattr(m6, "status", None) != "OK"):
        return dict(unavailable, reason="COMPLETE_RESPONSE_REQUIRED")
    t = getattr(m6, "time_s", ())
    z = getattr(m6, "section_z_m", ())
    rows = getattr(m6, "section_curvature_1_per_m", ())
    if (len(t) == 0 or len(z) == 0 or len(rows) != len(t)
            or any(len(row) != len(z) for row in rows)):
        return dict(unavailable, reason="CURVATURE_HISTORY_MISSING_OR_INVALID")
    if (not all(math.isfinite(x) for x in (*t, *z))
            or any(b <= a for a, b in zip(t, t[1:]))
            or any(not math.isfinite(k) for row in rows for k in row)):
        return dict(unavailable, reason="CURVATURE_HISTORY_MISSING_OR_INVALID")
    thresholds = {}
    for direction, sign in (("positive", 1), ("negative", -1)):
        point = getattr(getattr(m5, direction + "_critical_points", None), "cracking", None)
        k = getattr(point, "curvature_1_per_m", None)
        if k is not None and math.isfinite(k) and sign*k > 0:
            thresholds[sign] = abs(k)
    if not thresholds:
        return dict(unavailable, reason="SIGNED_BRANCH_THRESHOLDS_MISSING")
    missing = False
    peak = 0.
    first = None
    for time, row in zip(t, rows):
        for height, curvature in zip(z, row):
            if curvature == 0:
                continue
            sign = 1 if curvature > 0 else -1
            if sign not in thresholds:
                missing = True
                continue
            ratio = abs(curvature) / thresholds[sign]
            peak = max(peak, ratio)
            if ratio >= 1 and first is None:
                first = (time, height, sign)
    # A known crossing remains a crossing even if another branch is unknown.
    if missing and first is None:
        return dict(unavailable, reason="REQUIRED_SIGNED_BRANCH_THRESHOLD_MISSING")
    return dict(status="PARTIAL" if missing else "OK", threshold_reached=first is not None,
                first_time_s=first[0] if first else None,
                section_z_m=first[1] if first else None,
                first_direction=("positive" if first[2] > 0 else "negative") if first else None,
                maximum_utilization=peak,
                utilization_complete=not missing,
                scope=unavailable["scope"],
                interpretation="MODEL_CRACK_INITIATION_ONLY_NOT_CRACK_WIDTH_OR_SAFETY")


def branch_critical_summary(m5):
    """Explicit signed physical events and a separately labelled scan peak."""
    result = {}
    ultimate_established = (
        getattr(m5, "ultimate_status", None) == "ESTABLISHED")
    for direction in ("positive", "negative"):
        points = getattr(m5, direction + "_critical_points", None)
        events = {}
        for event, symbol in (("cracking", "cr"), ("yielding", "y"), ("ultimate", "u")):
            point = (getattr(points, event, None)
                     if event != "ultimate" or ultimate_established else None)
            events["M_" + symbol + "_Nm"] = None if point is None else point.moment_Nm
            events["kappa_" + symbol + "_1_per_m"] = None if point is None else point.curvature_1_per_m
            events[event + "_governing_condition"] = None if point is None else point.governing_condition
        physical_limit = getattr(points, "physical_limit", None)
        events["M_physical_limit_Nm"] = (
            None if physical_limit is None else physical_limit.moment_Nm)
        events["kappa_physical_limit_1_per_m"] = (
            None if physical_limit is None else physical_limit.curvature_1_per_m)
        events["physical_limit_governing_condition"] = (
            None if physical_limit is None
            else physical_limit.governing_condition)
        result[direction] = events
    result["ultimate_status"] = getattr(m5, "ultimate_status", None)
    result["diagnostic_scan_peak"] = {
        "M_peak_scan_Nm": getattr(m5, "M_peak_scan_Nm", None),
        "kappa_peak_scan_1_per_m": getattr(
            m5, "kappa_peak_scan_1_per_m", None),
        "critical_direction": getattr(
            m5, "critical_direction_peak_scan", None),
        "interpretation": "FINITE_SWEEP_DIAGNOSTIC_NOT_PHYSICAL_ULTIMATE",
    }
    return result


def response_extrema(m6):
    """Signed extrema and absolute maximum over ALL stored times; first tie wins.

    Positive/negative refer to signed max/min, including zero if that is the
    extremum. No extrapolation beyond the verified analysis interval is made.
    """
    t, u = m6.time_s, m6.displacement_m
    if not t or len(t) != len(u):
        return {}
    if not all(math.isfinite(x) for x in (*t, *u)):
        raise ValueError("INVALID_CALCULATION_HISTORY")
    ip = max(range(len(u)), key=u.__getitem__)
    im = min(range(len(u)), key=u.__getitem__)
    ia = max(range(len(u)), key=lambda i: abs(u[i]))
    result = dict(u_max_pos_m=u[ip], t_u_max_pos_s=t[ip],
                  u_max_neg_m=u[im], t_u_max_neg_s=t[im],
                  u_abs_max_m=abs(u[ia]), t_u_abs_max_s=t[ia])
    if m6.wall_height_m is not None and m6.wall_height_m > 0:
        for label, index in (("pos", ip), ("neg", im), ("abs", ia)):
            theta = math.atan(u[index] / m6.wall_height_m)
            result["chord_rotation_" + label + "_rad"] = abs(theta) if label == "abs" else theta
            result["chord_rotation_" + label + "_deg"] = math.degrees(result["chord_rotation_" + label + "_rad"])
            result["t_chord_rotation_" + label + "_s"] = t[index]
    return result
