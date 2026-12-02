"""
Paper trading (compte virtuel 1000$, aucun broker) de la methode R1 "sweep du range asiatique" sur
l'or (GC=F, Yahoo), memes regles que backtest_r1 dans backtest.py :
- Range asiatique = plus haut / plus bas 00:00-07:00 UTC.
- Fenetres : Londres 07:00-10:00 UTC et New York 13:00-16:00 UTC, un trade max par fenetre.
- Short : bougie 5m qui depasse le haut du range puis cloture dessous, baissiere, corps >= 50 %,
  derniere cloture 1H sous l'EMA50 1H. Long en miroir.
- SL = extreme de la meche +- 0.25 x ATR14 (5m). 75 % a 1.5R puis stop a l'entree, reste a 3R.
  Sortie forcee a 20:00 UTC. Risque 1 % du capital.
Usage : uv run --with pandas python asia_paper.py   (relance toutes les 5 min par le timer systemd)
"""
import os
from datetime import datetime, timezone

import pandas as pd

import common
from don_paper import fetch, notify

STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "asia_state.json")
START_EQUITY = 1000.0
RISK_PCT = 0.01
SPREAD = 0.3


def step(st, t, b, ctx, log):
    """Traite une bougie 5m cloturee."""
    day = str(t.date())
    if st["day"] != day:
        st.update(day=day, used=[])
    pos = st["pos"]
    if pos:
        d = pos["d"]
        hit = lambda lvl, fav: (b.High >= lvl) if (d == 1) == fav else (b.Low <= lvl)
        if hit(pos["sl"], False):
            px, why = pos["sl"], "BE" if pos["part"] else "stop"
        elif not pos["part"] and hit(pos["tp1"], True):
            gain = (d * (pos["tp1"] - pos["e"]) - SPREAD) * pos["oz"] * 0.75
            pos["pnl"] += gain
            pos.update(part=True, sl=pos["e"], oz=pos["oz"] * 0.25)
            log.append(f"PARTIEL 75% a 1.5R ({pos['tp1']:.2f}) -> {gain:+.2f}$, stop a l'entree")
            return
        elif pos["part"] and hit(pos["tp2"], True):
            px, why = pos["tp2"], "3R"
        elif t.hour >= 20:
            px, why = float(b.Close), "sortie 20h UTC"
        else:
            return
        pnl = pos["pnl"] + (d * (px - pos["e"]) - (0 if pos["part"] else SPREAD)) * pos["oz"]
        st["equity"] = round(st["equity"] + pnl, 2)
        st["trades"].append({"time": pos["t"], "dir": "buy" if d == 1 else "sell", "entry": pos["e"],
                             "exit": round(px, 2), "why": why, "pnl": round(pnl, 2), "R": round(pnl / pos["riskusd"], 3)})
        log.append(f"CLOTURE {'LONG' if d == 1 else 'SHORT'} ({why}) a {px:.2f} -> {pnl:+.2f}$ | equity {st['equity']:.2f}$")
        st["pos"] = None
        return

    win = "L" if 7 <= t.hour < 10 else ("NY" if 13 <= t.hour < 16 else None)
    rng = ctx["ranges"].get(day)
    if win is None or win in st["used"] or rng is None or pd.isna(ctx["atr"].get(t)):
        return
    h = t.floor("1h")
    above = ctx["h1_above"].get(h)
    if above is None or pd.isna(above):
        return
    rh, rl = rng
    body = abs(b.Close - b.Open) / max(b.High - b.Low, 1e-9)
    if not above and b.High > rh and b.Close < rh and b.Close < b.Open and body >= 0.5:
        d, e, sl = -1, float(b.Close), float(b.High + 0.25 * ctx["atr"][t])
    elif above and b.Low < rl and b.Close > rl and b.Close > b.Open and body >= 0.5:
        d, e, sl = 1, float(b.Close), float(b.Low - 0.25 * ctx["atr"][t])
    else:
        return
    r = abs(e - sl)
    riskusd = st["equity"] * RISK_PCT
    st["used"].append(win)
    st["pos"] = {"d": d, "e": round(e, 2), "sl": round(sl, 2), "tp1": round(e + d * 1.5 * r, 2),
                 "tp2": round(e + d * 3 * r, 2), "oz": riskusd / r, "part": False, "pnl": 0.0,
                 "t": str(t), "riskusd": riskusd}
    log.append(f"ENTREE {'LONG' if d == 1 else 'SHORT'} ({'Londres' if win == 'L' else 'New York'}) a {e:.2f}, "
               f"SL {sl:.2f}, TP1 {st['pos']['tp1']:.2f}, TP2 {st['pos']['tp2']:.2f}, risque {riskusd:.2f}$ "
               f"(range asiatique {rl:.2f}-{rh:.2f})")


def main():
    st = common.load_state(STATE, {
        "equity": START_EQUITY, "pos": None, "trades": [], "last_bar": None, "day": None, "used": []})
    m5 = fetch("5m", "5d").iloc[:-1]  # bougie en cours exclue
    h1 = fetch("60m", "1mo")
    ema = h1["Close"].ewm(span=50, adjust=False).mean()
    # a l'heure h, on ne connait que la bougie 1H precedente (cloturee)
    h1_above = (h1["Close"] > ema).shift(1)
    tr = pd.concat([m5.High - m5.Low, (m5.High - m5.Close.shift()).abs(),
                    (m5.Low - m5.Close.shift()).abs()], axis=1).max(axis=1)
    ranges = {}
    for day, d in m5.groupby(m5.index.date):
        asia = d[d.index.hour < 7]
        if len(asia) >= 60:
            ranges[str(day)] = (float(asia.High.max()), float(asia.Low.min()))
    ctx = {"atr": tr.rolling(14).mean(), "h1_above": h1_above, "ranges": ranges}

    if st["last_bar"] is None:
        st["last_bar"] = str(m5.index[-1])
    new = m5[m5.index > pd.Timestamp(st["last_bar"])]
    log = []
    for t, b in new.iterrows():
        step(st, t, b, ctx, log)
    if len(new):
        st["last_bar"] = str(new.index[-1])
    common.save_state(STATE, st)

    today = str(datetime.now(timezone.utc).date())
    rng = ranges.get(today)
    last = float(m5["Close"].iloc[-1])
    print(f"=== [Range asiatique] Or {last:.2f} — {datetime.now(timezone.utc):%H:%M UTC} — range du jour "
          + (f"{rng[1]:.2f}-{rng[0]:.2f}" if rng else "pas encore forme") + " ===")
    for l in log:
        print("  " + l)
    p = st["pos"]
    print(f"Equity {st['equity']:.2f}$ | trades {len(st['trades'])} | position : "
          + (f"{'LONG' if p['d'] == 1 else 'SHORT'} {p['e']:.2f}, SL {p['sl']:.2f}" if p else "aucune"))
    if log:
        notify("🌏 Or — range asiatique (paper)", "\n".join(log))


if __name__ == "__main__":
    main()
