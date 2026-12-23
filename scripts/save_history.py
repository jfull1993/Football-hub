"""Saves a snapshot of every model line and sportsbook line, so they can be scored against real results later.
Appends to data/pick_history.csv (one row per player, stat and game; re-running the same day replaces that day's rows).
Each row also records the models' chance at the sportsbook's line and the sportsbook's own chance, so the best mix of
model and sportsbook can be worked out from real results later."""
import csv
import os
import re
import sys
from datetime import datetime, timezone

PROPS = "data/props.csv"
PROPS_B = "data/props_b.csv"
PROPS_BP = "data/props_bplus.csv"
PROPS_C = "data/props_c.csv"
PROPS_D = "data/props_d.csv"
PROPS_E = "data/props_e.csv"
PROPS_F = "data/props_f.csv"
BOOK = "data/book_props.csv"
OUT = "data/pick_history.csv"
FIELDS = ["saved_on", "game_id", "gameday", "gsis_id", "name", "pos", "team", "opp", "stat",
          "a_line", "a_mean", "a_p_over", "b_line", "b_mean", "b_p_over", "book_line",
          "b_p_at_book", "bp_p_at_book", "book_p_over", "c_mean", "c_p_at_book", "d_mean", "d_p_at_book", "e_mean", "e_p_at_book", "f_mean", "f_p_at_book"]


def read(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def norm(s):
    s = re.sub(r"[^a-z ]", " ", (s or "").lower())
    s = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b", "", s)
    return re.sub(r"\s+", " ", s).strip()


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def implied(price):
    n = num(price)
    if n is None or n == 0:
        return None
    return -n / (-n + 100) if n < 0 else 100 / (n + 100)


def book_chances():
    """(player, stat) -> the sportsbook's own chance of the Over, margin removed, at the middle line."""
    by = {}
    for r in read(BOOK):
        by.setdefault((norm(r.get("player")), r.get("stat")), []).append(r)
    out = {}
    for key, rows in by.items():
        if key[1] == "anytime_td":
            ps = [implied(r.get("over_price")) for r in rows]
            ps = [p for p in ps if p is not None]
        else:
            lines = sorted(num(r.get("line")) for r in rows if num(r.get("line")) is not None)
            if not lines:
                continue
            mid = lines[len(lines) // 2] if len(lines) % 2 else (lines[len(lines) // 2 - 1] + lines[len(lines) // 2]) / 2
            ps = []
            for r in rows:
                if num(r.get("line")) != mid:
                    continue
                o, u = implied(r.get("over_price")), implied(r.get("under_price"))
                if o is not None and u is not None:
                    ps.append(o / (o + u))
                elif o is not None:
                    ps.append(o)
        if ps:
            out[key] = sum(ps) / len(ps)
    return out


def main():
    props = read(PROPS)
    if not props:
        print("data/props.csv is missing or empty; nothing to save.")
        sys.exit(0)
    pb = {(r["gsis_id"], r["stat"]): r for r in read(PROPS_B)}
    pp = {(r["gsis_id"], r["stat"]): r for r in read(PROPS_BP)}
    pc = {(r["gsis_id"], r["stat"]): r for r in read(PROPS_C)}
    pd_ = {(r["gsis_id"], r["stat"]): r for r in read(PROPS_D)}
    pe_ = {(r["gsis_id"], r["stat"]): r for r in read(PROPS_E)}
    pf_ = {(r["gsis_id"], r["stat"]): r for r in read(PROPS_F)}
    bk = book_chances()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    new = []
    for p in props:
        b = pb.get((p["gsis_id"], p["stat"]), {})
        q = pp.get((p["gsis_id"], p["stat"]), {})
        m = pc.get((p["gsis_id"], p["stat"]), {})
        dm = pd_.get((p["gsis_id"], p["stat"]), {})
        em = pe_.get((p["gsis_id"], p["stat"]), {})
        fm = pf_.get((p["gsis_id"], p["stat"]), {})
        bc = bk.get((norm(p["name"]), p["stat"]))
        new.append({"saved_on": today, "game_id": p["game_id"], "gameday": p["gameday"], "gsis_id": p["gsis_id"],
                    "name": p["name"], "pos": p["pos"], "team": p["team"], "opp": p["opp"], "stat": p["stat"],
                    "a_line": p.get("line", ""), "a_mean": p.get("mean", ""), "a_p_over": p.get("p_over", ""),
                    "b_line": b.get("b_line", ""), "b_mean": b.get("b_mean", ""), "b_p_over": b.get("b_p_over", ""),
                    "book_line": b.get("book_line", ""),
                    "b_p_at_book": b.get("b_p_at_book", ""), "bp_p_at_book": q.get("bp_p_at_book", ""),
                    "c_mean": m.get("c_mean", ""), "c_p_at_book": m.get("c_p_at_book", ""),
                    "d_mean": dm.get("d_mean", ""), "d_p_at_book": dm.get("d_p_at_book", ""),
                    "e_mean": em.get("e_mean", ""), "e_p_at_book": em.get("e_p_at_book", ""),
                    "f_mean": fm.get("f_mean", ""), "f_p_at_book": fm.get("f_p_at_book", ""),
                    "book_p_over": "" if bc is None else round(bc, 4)})
    old = [r for r in read(OUT) if r.get("saved_on") != today]
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows([{k: r.get(k, "") for k in FIELDS} for r in old])
        w.writerows(new)
    print(f"Saved {len(new)} rows for {today}. History now holds {len(old) + len(new)} rows.")


if __name__ == "__main__":
    main()
