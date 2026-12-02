"""
Paper trading (compte virtuel 1000$, aucun broker) de la fenetre New York 12:30-14:30 UTC sur l'or (GC=F),
issue de l'analyse du 2026-10-09 sur 10 seances (pic souvent a 12:30-12:45 puis retour, grosses
seances de Londres retracees). Regles, un trade max par jour, entrees entre 12:45 et 14:00 UTC :
- Londres = plus haut / plus bas / variation 07:00-12:30 UTC.
- Regle A "fade Londres" (prioritaire) : si Londres a bouge de 30$ ou plus, trade a contre-sens sur la
  premiere bougie 5m de couleur opposee (corps >= 50 %). SL = extreme de la fenetre + 1$, TP = 2R.
- Regle B "fausse cassure" : le prix a depasse le plus haut de Londres pendant la fenetre puis une bougie
  5m baissiere (corps >= 50 %) cloture dessous -> short. SL = plus haut de la fenetre + 1$,
  TP = plus bas de Londres (au moins 1.5R). Long en miroir sur le plus bas de Londres.
- SL minimum 4$. Sortie forcee a 14:30 UTC. Risque 1 % du capital.
Chaque jour a 14:30 un bilan de la fenetre est envoye (notification + Gmail/WhatsApp, voir remote_notify.py)
pour verifier si le schema observe se repete.
Usage : uv run --with pandas python ny_paper.py [--backtest]
"""
import os
import sys
from datetime import datetime, timezone

import pandas as pd

import common
from don_paper import fetch

STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ny_state.json")
START_EQUITY = 1000.0
RISK_PCT = 0.01
SPREAD = 0.3
FADE_MOVE = 30.0
SL_MIN = 4.0


def new_state():
    return {"equity": START_EQUITY, "pos": None, "trades": [], "days": [], "last_bar": None,
            "day": None, "done": False, "lon": None, "w": None}


def hm(t):
    return t.hour * 60 + t.minute


def close_pos(st, px, why, log):
    pos = st["pos"]
    d = pos["d"]
    pnl = (d * (px - pos["e"]) - SPREAD) * pos["oz"]
    st["equity"] = round(st["equity"] + pnl, 2)
    st["trades"].append({"time": pos["t"], "rule": pos["rule"], "dir": "buy" if d == 1 else "sell",
                         "entry": pos["e"], "exit": round(px, 2), "why": why, "pnl": round(pnl, 2),
                         "R": round(pnl / pos["riskusd"], 2)})
    log.append(f"CLOTURE {'LONG' if d == 1 else 'SHORT'} ({why}) a {px:.2f} -> {pnl:+.2f}$ "
               f"({pnl / pos['riskusd']:+.2f}R) | equity {st['equity']:.2f}$")
    st["pos"] = None


def report(st):
    """Bilan de la fenetre du jour, compare au schema observe."""
    lon, w = st["lon"], st["w"]
    net = w["c"] - w["o"]
    early_top = w["t_hi"] <= "12:45"
    fade_ok = abs(lon["move"]) >= FADE_MOVE and (net > 0) != (lon["move"] > 0)
    t = [x for x in st["trades"] if x["time"].startswith(st["day"])]
    rec = {"day": st["day"], "london": round(lon["move"], 1), "net": round(net, 1), "range": round(w["h"] - w["l"], 1),
           "t_hi": w["t_hi"], "t_lo": w["t_lo"], "early_top": early_top,
           "sweep_hi": w["h"] > lon["h"], "sweep_lo": w["l"] < lon["l"],
           "trade_R": t[0]["R"] if t else None}
    st["days"].append(rec)
    n = len(st["days"])
    down = sum(d["net"] < 0 for d in st["days"])
    tops = sum(d["early_top"] for d in st["days"])
    trades = [x for x in st["trades"]]
    wins = sum(x["pnl"] > 0 for x in trades)
    lines = [
        f"Londres (07h-12h30) : {lon['move']:+.1f}$ (range {lon['l']:.1f}-{lon['h']:.1f})",
        f"Fenetre 12h30-14h30 : {w['o']:.1f} -> {w['c']:.1f} = {net:+.1f}$, amplitude {w['h'] - w['l']:.1f}$",
        f"Plus haut a {w['t_hi']}, plus bas a {w['t_lo']}"
        + (" — pic du debut puis retour : schema CONFIRME" if early_top and net < 0 else ""),
        f"Cassure plus haut Londres : {'oui' if rec['sweep_hi'] else 'non'} | plus bas : {'oui' if rec['sweep_lo'] else 'non'}",
    ]
    if abs(lon["move"]) >= FADE_MOVE:
        lines.append(f"Grosse seance de Londres -> retracement : {'CONFIRME' if fade_ok else 'RATE'}")
    lines.append(f"Trade du jour : {t[0]['rule']} {t[0]['dir']} {t[0]['R']:+.2f}R ({t[0]['pnl']:+.2f}$)" if t
                 else "Trade du jour : aucun signal")
    lines.append(f"Cumul {n} jours : fenetre baissiere {down}/{n}, pic avant 12h45 {tops}/{n} | "
                 f"trades {wins}/{len(trades)} gagnants, equity {st['equity']:.2f}$")
    return "\n".join(lines)


def step(st, t, b, log, reports):
    day = str(t.date())
    if st["day"] != day:
        st.update(day=day, done=False, lon=None, w=None)
    m = hm(t)
    if 7 * 60 <= m < 12 * 60 + 30:  # construction de la seance de Londres
        lon = st.get("lon_build") if st.get("lon_build", {}).get("day") == day else None
        if lon is None:
            lon = {"day": day, "o": float(b.Open), "h": float(b.High), "l": float(b.Low)}
        lon.update(h=max(lon["h"], float(b.High)), l=min(lon["l"], float(b.Low)), c=float(b.Close))
        st["lon_build"] = lon
        return
    if not (12 * 60 + 30 <= m < 14 * 60 + 30):
        return
    if st["lon"] is None:
        lb = st.get("lon_build")
        if not lb or lb["day"] != day:
            return  # pas de donnees Londres ce jour-la
        st["lon"] = {"h": lb["h"], "l": lb["l"], "move": lb["c"] - lb["o"]}
        st["w"] = {"o": float(b.Open), "h": float(b.High), "l": float(b.Low), "c": float(b.Close),
                   "t_hi": f"{t:%H:%M}", "t_lo": f"{t:%H:%M}"}
    lon, w = st["lon"], st["w"]
    if b.High > w["h"]:
        w.update(h=float(b.High), t_hi=f"{t:%H:%M}")
    if b.Low < w["l"]:
        w.update(l=float(b.Low), t_lo=f"{t:%H:%M}")
    w["c"] = float(b.Close)

    pos = st["pos"]
    if pos:
        d = pos["d"]
        if (b.Low <= pos["sl"]) if d == 1 else (b.High >= pos["sl"]):
            close_pos(st, pos["sl"], "stop", log)
        elif (b.High >= pos["tp"]) if d == 1 else (b.Low <= pos["tp"]):
            close_pos(st, pos["tp"], "TP", log)
    elif not st["done"] and 12 * 60 + 45 <= m <= 14 * 60:
        rng = max(float(b.High - b.Low), 1e-9)
        body = abs(float(b.Close - b.Open)) / rng
        bear, bull = b.Close < b.Open and body >= 0.5, b.Close > b.Open and body >= 0.5
        sig = None
        if abs(lon["move"]) >= FADE_MOVE:
            if lon["move"] > 0 and bear:
                sig = ("fade Londres", -1, None)
            elif lon["move"] < 0 and bull:
                sig = ("fade Londres", 1, None)
        elif w["h"] > lon["h"] and b.Close < lon["h"] and bear:
            sig = ("fausse cassure", -1, lon["l"])
        elif w["l"] < lon["l"] and b.Close > lon["l"] and bull:
            sig = ("fausse cassure", 1, lon["h"])
        if sig:
            rule, d, target = sig
            e = float(b.Close)
            sl = w["h"] + 1 if d == -1 else w["l"] - 1
            if abs(e - sl) < SL_MIN:
                sl = e - d * SL_MIN
            r = abs(e - sl)
            tp = e + d * 2 * r if target is None else (target if d * (target - e) >= 1.5 * r else e + d * 1.5 * r)
            riskusd = st["equity"] * RISK_PCT
            st["done"] = True
            st["pos"] = {"d": d, "e": round(e, 2), "sl": round(sl, 2), "tp": round(tp, 2), "oz": riskusd / r,
                         "t": str(t), "rule": rule, "riskusd": riskusd}
            log.append(f"ENTREE {'LONG' if d == 1 else 'SHORT'} ({rule}) a {e:.2f}, SL {sl:.2f}, TP {tp:.2f}, "
                       f"risque {riskusd:.2f}$ (Londres {lon['l']:.1f}-{lon['h']:.1f}, {lon['move']:+.1f}$)")

    if m == 14 * 60 + 25:  # derniere bougie de la fenetre
        if st["pos"]:
            close_pos(st, float(b.Close), "sortie 14h30", log)
        reports.append(report(st))


def run(st, bars, log, reports):
    for t, b in bars.iterrows():
        step(st, t, b, log, reports)
    if len(bars):
        st["last_bar"] = str(bars.index[-1])


def backtest():
    st, log, reports = new_state(), [], []
    run(st, fetch("5m", "1mo"), log, reports)
    for x in st["trades"]:
        print(x)
    print(reports[-1] if reports else "aucun jour complet")


def main():
    st = common.load_state(STATE, new_state())
    m5 = fetch("5m", "5d").iloc[:-1]  # bougie en cours exclue
    if st["last_bar"] is None:  # demarrage : on reprend la journee en cours pour avoir Londres
        today = m5.index[-1].normalize()
        st["last_bar"] = str(m5[m5.index < today].index[-1])
    log, reports = [], []
    run(st, m5[m5.index > pd.Timestamp(st["last_bar"])], log, reports)
    common.save_state(STATE, st)

    p = st["pos"]
    print(f"=== [Fenetre NY] Or {float(m5.Close.iloc[-1]):.2f} — {datetime.now(timezone.utc):%H:%M UTC} — "
          f"equity {st['equity']:.2f}$ | trades {len(st['trades'])} | position : "
          + (f"{'LONG' if p['d'] == 1 else 'SHORT'} {p['e']:.2f}, SL {p['sl']:.2f}, TP {p['tp']:.2f}" if p else "aucune")
          + " ===")
    for l in log + reports:
        print("  " + l.replace("\n", "\n  "))
    if log:
        common.alert("🗽 Or fenetre NY (paper) — trade", "\n".join(log), remote=True)
    for r in reports:
        common.alert(f"🗽 Or bilan 12h30-14h30 du {st['day']}", r, remote=True)


if __name__ == "__main__":
    backtest() if "--backtest" in sys.argv else main()
