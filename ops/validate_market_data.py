#!/usr/bin/env python
"""Bharat Market Lab -- timestamp-aware market-data validation.

Read-only checks against a running server (never mutates anything):

  * quote arithmetic: change == ltp - prev, pct == change/prev*100,
    pct_display sign/dp consistency (documented tolerances below)
  * freshness honesty: provider source time vs server fetch time is kept
    distinct; a row with no provider timestamp is "fetch_time_only" and is
    never claimed to be definitively live
  * cross-route agreement for the same instrument (pulse vs tick), only
    when both rows describe the same session and aligned timestamps
  * provider comparison: like-for-like statuses, not-comparable reasons
  * option chain: spot/prev arithmetic, expiry, PCR/max-pain scope present,
    below-intrinsic / invalid IV counts reported (never "fixed")
  * sector breadth labelled as calculated constituent breadth, not an
    official NSE sector index
  * session calendar state (open / closed / holiday / unknown)

This is a sample validation, not a full-universe or full-chain audit.
Fixtures for every state live in tests/test_market_data_validation.py.

    python ops/validate_market_data.py [--base http://localhost:8810]
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime, timezone

ABS_TOL = 0.011          # paise-level rounding on an index level
PCT_TOL = 0.02          # pct rounded to 2dp by the UI
ALIGN_SEC = 90          # provider_compare's documented alignment window
STATUSES = {"fresh", "delayed", "stale", "unavailable", "closed", "invalid", "unverified", "unknown"}


def get(base: str, path: str, timeout: float = 60.0):
    req = urllib.request.Request(base.rstrip("/") + path, headers={"User-Agent": "bml-validate"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return json.loads(res.read().decode())
    except Exception as exc:
        return {"error": f"unreachable: {type(exc).__name__}"}


def now_stamps() -> dict:
    utc = datetime.now(timezone.utc)
    ist = utc.astimezone(timezone.utc).replace(tzinfo=None)  # placeholder, IST fixed offset below
    from datetime import timedelta
    ist = (utc + timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d %H:%M:%S IST")
    return {"utc": utc.strftime("%Y-%m-%dT%H:%M:%SZ"), "ist": ist}


# ---------------------------------------------------------------- helpers
def check_quote_arithmetic(row: dict) -> list[str]:
    """Arithmetic issues for one quote row (empty list == consistent)."""
    issues = []
    ltp, prev, chg = row.get("ltp"), row.get("prev"), row.get("change")
    pct = row.get("pct")
    if ltp is None or chg is None or prev is None:
        if ltp is None and (chg not in (None, 0) or pct not in (None, 0)):
            issues.append("missing ltp but change/pct present")
        return issues
    if abs(chg - (ltp - prev)) > ABS_TOL:
        issues.append(f"change {chg} != ltp-prev {round(ltp - prev, 4)}")
    if prev > 0 and pct is not None:
        if abs(pct - (chg / prev) * 100) > PCT_TOL:
            issues.append(f"pct {pct} != change/prev {round(chg / prev * 100, 4)}")
    disp = row.get("pct_display")
    if disp and disp != "—" and pct is not None:
        num = disp.replace("\u2212", "-").replace("%", "").replace("bp", "").strip()
        try:
            shown = float(num)
        except ValueError:
            issues.append(f"unparseable pct_display {disp!r}")
            return issues
        scale = 100 if disp.endswith("bp") else 1
        if abs(shown / scale - pct) > 0.005:
            issues.append(f"pct_display {disp} disagrees with pct {pct}")
        if (pct > 0 and shown < 0) or (pct < 0 and shown > 0) or (pct == 0 and shown != 0):
            issues.append(f"pct_display sign disagrees with pct {pct}")
    return issues


def freshness_claim(row: dict, market: str | None = None) -> dict:
    """What the row's own fields actually justify claiming."""
    st = row.get("status")
    src_t, fetch_t = row.get("source_time"), row.get("fetch_time")
    basis = row.get("freshness_basis") or ("source_time" if src_t else "fetch_time_only" if fetch_t else "none")
    is_live = bool(row.get("is_live"))
    claim = "unknown"
    if st == "closed":
        claim = "closed_official"
    elif st in ("stale", "unavailable", "invalid", "unverified"):
        claim = st
    elif st == "delayed":
        claim = "delayed"
    elif st == "fresh":
        claim = "live" if (src_t and basis != "fetch_time_only") else "fresh_fetch_time_only"
    contradiction = is_live and st in ("stale", "unavailable", "invalid", "unverified", "closed")
    return {"status": st, "basis": basis, "source_time": src_t, "fetch_time": fetch_t,
            "is_live": is_live, "claim": claim, "contradiction": contradiction}


def cross_route(left: dict, right: dict) -> dict:
    """Compare one instrument across two API routes, honestly."""
    lt = left.get("ltp"), right.get("ltp")
    if lt[0] is None or lt[1] is None:
        return {"comparable": False, "reason": "missing value on one route"}
    t0, t1 = left.get("fetch_time"), right.get("fetch_time")
    try:
        d0 = datetime.fromisoformat(str(t0).replace("Z", "+00:00"))
        d1 = datetime.fromisoformat(str(t1).replace("Z", "+00:00"))
        skew = abs((d0 - d1).total_seconds())
    except Exception:
        skew = None
    if skew is not None and skew > ALIGN_SEC:
        return {"comparable": False, "reason": f"fetch times {int(skew)}s apart (>{ALIGN_SEC}s)"}
    out = {"comparable": True, "ltp_diff": round(lt[0] - lt[1], 4),
           "prev_diff": round((left.get("prev") or 0) - (right.get("prev") or 0), 4),
           "status": [left.get("status"), right.get("status")], "skew_sec": skew}
    out["ok"] = abs(out["ltp_diff"]) <= ABS_TOL and abs(out["prev_diff"]) <= ABS_TOL
    return out


# ------------------------------------------------------------------- live
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8810")
    args = ap.parse_args()
    base = args.base
    stamps = now_stamps()
    print(f"market-data validation · base={base} · {stamps['utc']} ({stamps['ist']})")
    fails, notes = [], []

    def result(name, ok, detail=""):
        print(f"{'PASS' if ok else 'FAIL'} {name}" + (f" :: {detail}" if detail else ""))
        if not ok:
            fails.append(name)

    def note(msg):
        notes.append(msg)
        print(f"NOTE {msg}")

    # --- pulse ------------------------------------------------------
    pulse = get(base, "/api/pulse")
    if "error" in pulse:
        result("pulse reachable", False, pulse["error"])
        pulse = {}
    else:
        result("pulse reachable", True)
    market = pulse.get("market")
    idx = pulse.get("indices") or {}
    for sym, row in sorted(idx.items()):
        issues = check_quote_arithmetic(row)
        result(f"pulse {sym} arithmetic", not issues, "; ".join(issues))
        f = freshness_claim(row, market)
        if f["contradiction"]:
            result(f"pulse {sym} freshness contradiction", False,
                   f"is_live={f['is_live']} status={f['status']}")
        if f["basis"] == "fetch_time_only":
            note(f"pulse {sym}: no provider timestamp -> fetch_time_only; not claimed live")
        if f["status"] and f["status"] not in STATUSES:
            result(f"pulse {sym} status vocabulary", False, str(f["status"]))

    # --- tick vs pulse (same instrument, aligned only) ---------------
    tick = get(base, "/api/tick?syms=" + ",".join(sorted(idx)) if idx else "/api/tick?syms=NIFTY")
    stocks = (tick.get("stocks") or {}) if isinstance(tick, dict) else {}
    for sym, prow in sorted(idx.items()):
        trow = stocks.get(sym)
        if not trow:
            note(f"{sym}: absent from /api/tick response (partial data, not fabricated)")
            continue
        cmp = cross_route(prow, trow)
        if not cmp["comparable"]:
            note(f"{sym}: pulse vs tick not comparable - {cmp['reason']}")
        else:
            result(f"{sym} pulse vs tick agree", cmp["ok"],
                   f"ltp_diff={cmp['ltp_diff']} prev_diff={cmp['prev_diff']} status={cmp['status']}")

    # --- provider comparison (read-only snapshots) -------------------
    pc = get(base, "/api/providers/compare")
    comps = (pc.get("comparisons") or []) if isinstance(pc, dict) else []
    for c in comps[:8]:
        st = c.get("status")
        if st == "not_comparable":
            ok = bool(c.get("not_comparable_reason"))
            result(f"compare {c.get('symbol')} not-comparable has reason", ok, str(c.get("not_comparable_reason")))
        else:
            result(f"compare {c.get('symbol')} {st}", st in ("within_tolerance", "outside_tolerance"),
                   f"abs={c.get('absolute_diff')} pct={c.get('percent_diff')}")
    if not comps:
        note("provider comparison: no like-for-like pairs in this snapshot")

    # --- option chain ----------------------------------------------
    oc = get(base, "/api/optionchain", timeout=90)
    if "error" in oc:
        note(f"option chain unavailable ({oc['error']}); no value substituted")
    else:
        spot, prev = oc.get("spot"), oc.get("prev_close")
        if spot is not None and prev is not None and oc.get("change") is not None:
            result("option spot arithmetic", abs(oc["change"] - (spot - prev)) <= ABS_TOL,
                   f"change={oc.get('change')} spot-prev={round(spot - prev, 2)}")
        result("option expiry present", bool(oc.get("expiry")), str(oc.get("expiry")))
        scope = json.dumps(oc)
        result("option scope words present", "scope" in scope.lower(), "")
        rows = oc.get("rows") or oc.get("chain") or []
        below = [r for r in rows if isinstance(r, dict) and r.get("below_intrinsic")]
        bad_iv = [r for r in rows if isinstance(r, dict) and r.get("iv_valid") is False]
        note(f"option warnings preserved: {len(rows)} rows, {len(below)} below-intrinsic, {len(bad_iv)} invalid IV (not modified)")

    # --- breadth labelling -----------------------------------------
    try:
        req = urllib.request.Request(base.rstrip("/") + "/", headers={"User-Agent": "bml-validate"})
        with urllib.request.urlopen(req, timeout=30) as res:
            html = res.read().decode("utf-8", "ignore")
    except Exception:
        html = ""
    result("sector breadth labelled as calculated",
           "equal-weighted" in html and "not an official NSE sector index" in html)

    # --- session calendar -----------------------------------------
    cal = get(base, "/api/calendar")
    if "error" in cal:
        note(f"calendar unavailable ({cal['error']})")
    else:
        today = cal.get("today") or {}
        note(f"session {today.get('date')}: {today.get('status')} ({today.get('reason')})")

    print(f"\nSUMMARY {len(fails)} failure(s), {len(notes)} note(s). "
          f"Sample validation only - not every stock or option contract.")
    if fails:
        print("FAILED: " + ", ".join(fails))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
