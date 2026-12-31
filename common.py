"""Shared helpers for the StatLine data scripts (news, betting lines, trend rows)."""
import json
import time
import urllib.request


def get_json(url, tries=3):
    last = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "statline/1.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as e:
            last = e
            time.sleep(1 + k)
    raise last


def fetch_news(sport_path, limit=8):
    """Headlines and links only, from ESPN's public news feed."""
    url = f"https://site.api.espn.com/apis/site/v2/sports/{sport_path}/news?limit={limit}"
    try:
        data = get_json(url)
    except Exception as e:
        print("Could not load news:", e)
        return []
    out = []
    for a in data.get("articles", []):
        h = a.get("headline")
        u = ((a.get("links") or {}).get("web") or {}).get("href")
        if h and u:
            out.append({"h": h, "u": u, "d": a.get("published", "")})
    return out[:limit]


def parse_line(details, home, away):
    """ESPN 'details' text like 'BOS -3.5' -> the HOME team's spread (negative = home favored)."""
    if not details:
        return None
    s = str(details).strip().upper()
    if s in ("EVEN", "PK", "PICK", "PICKEM", "PICK'EM"):
        return 0.0
    parts = s.split()
    if len(parts) != 2:
        return None
    try:
        n = float(parts[1])
    except ValueError:
        return None
    if parts[0] == home.upper():
        return n
    if parts[0] == away.upper():
        return -n
    return None


def line_text(home_spread, home, away):
    """Readable spread, like 'CLE -3.5'."""
    if home_spread is None:
        return None
    if home_spread == 0:
        return "Pick'em"
    fav, n = (home, -home_spread) if home_spread < 0 else (away, home_spread)
    return f"{fav} -{abs(n):g}"


def rec(w, l, t=0):
    return f"{w}-{l}" + (f"-{t}" if t else "")


def trend_rows(games, is_home=None, fav=None, unit="Points"):
    """games: this team's finished games, newest first. Each is a dict:
       home (True/False/None), pf, pa, exp (expected margin from the spread, or None), tot (total line, or None)."""
    last = games[:10]
    if not last:
        return []
    n = len(last)

    def su(g):
        return (g["pf"] > g["pa"]) - (g["pf"] < g["pa"])

    def cover(g):
        m = g["pf"] - g["pa"]
        return (m > g["exp"]) - (m < g["exp"])

    def over(g):
        t = g["pf"] + g["pa"]
        return (t > g["tot"]) - (t < g["tot"])

    def tally(gs, f):
        w = sum(1 for g in gs if f(g) == 1)
        l = sum(1 for g in gs if f(g) == -1)
        return w, l, len(gs) - w - l

    rows = [[f"Last {n} straight up", rec(*tally(last, su))]]
    if len(games) >= 5:
        rows.append(["Last 5 straight up", rec(*tally(games[:5], su))])
    s = su(games[0])
    if s != 0:
        k = 0
        for g in games:
            if su(g) == s:
                k += 1
            else:
                break
        rows.append(["Current streak", ("W" if s == 1 else "L") + str(k)])
    rows.append([f"{unit} scored per game (last {n})", f"{sum(g['pf'] for g in last) / n:.1f}"])
    rows.append([f"{unit} allowed per game (last {n})", f"{sum(g['pa'] for g in last) / n:.1f}"])
    rows.append([f"Combined {unit.lower()} per game (last {n})", f"{sum(g['pf'] + g['pa'] for g in last) / n:.1f}"])

    ats = [g for g in last if g.get("exp") is not None]
    if ats:
        rows.append([f"Against the spread ({len(ats)} games with lines)", rec(*tally(ats, cover))])
    ou = [g for g in last if g.get("tot") is not None]
    if ou:
        rows.append([f"Over / under ({len(ou)} games with lines)", rec(*tally(ou, over))])

    if is_home is not None:
        loc = [g for g in games[:20] if g.get("home") is is_home]
        if len(loc) >= 3:
            word = "At home" if is_home else "On the road"
            rows.append([f"{word} straight up (last {len(loc)})", rec(*tally(loc, su))])
            la = [g for g in loc if g.get("exp") is not None]
            if len(la) >= 3:
                rows.append([f"{word} against the spread (last {len(la)})", rec(*tally(la, cover))])
    if fav is not None:
        role = [g for g in games[:20] if g.get("exp") is not None and (g["exp"] > 0) == fav]
        if len(role) >= 3:
            rows.append([f"ATS as {'a favorite' if fav else 'an underdog'} (last {len(role)})", rec(*tally(role, cover))])
    return rows
