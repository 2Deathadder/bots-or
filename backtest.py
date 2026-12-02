"""
Backtest comparatif sur l'or (GC=F, Yahoo) :
  A) Don Vo "wick entries" : memes regles que don_paper.py (zones 1H, biais 4H, SL structure 4H,
     BE +1.5$, trail, TP 6$), taille fixe 0.06 lot sur 1000$.
  B) R1 "sweep du range asiatique" : range 00-07 UTC, fenetres 07-10 et 13-16 UTC, meche au-dela
     du range + cloture M5 de retour dedans avec corps >= 50%, filtre EMA50 H1, SL meche +- 0.25 ATR14,
     75% a 1.5R puis BE, reste a 3R, sortie forcee 20:00 UTC, risque 1%.
Sans lookahead : un swing n'est utilisable qu'une fois confirme (2 bougies apres), le contexte 1H/4H
n'utilise que des bougies cloturees. Si SL et TP sont touches dans la meme bougie 5m -> SL.
Usage : uv run --with pandas --with numpy python backtest.py <gc_5m.json> <gc_60m.json>
"""
import json
import sys

import numpy as np
import pandas as pd

import don_paper as D

SPREAD = D.SPREAD


def load(path):
    res = json.load(open(path))["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    df = pd.DataFrame({"t": res["timestamp"], "Open": q["open"], "High": q["high"],
                       "Low": q["low"], "Close": q["close"]}).dropna()
    df["t"] = pd.to_datetime(df["t"], unit="s", utc=True)
    return df.set_index("t").sort_index()


def confirmed_swings(df, n=2):
    """Liste (temps_de_confirmation, prix) des swings highs/lows."""
    H, L = df["High"].values, df["Low"].values
    hi, lo = [], []
    for i in range(n, len(df) - n):
        conf = df.index[i + n] + (df.index[1] - df.index[0])
        if H[i] == H[i - n:i + n + 1].max():
            hi.append((conf, float(H[i])))
        if L[i] == L[i - n:i + n + 1].min():
            lo.append((conf, float(L[i])))
    return hi, lo


def stats(name, trades, start, equity_curve, unit):
    t = pd.DataFrame(trades)
    if t.empty:
        print(f"\n### {name}\nAucun trade.")
        return
    wins = t[t.pnl > 0]
    loss = t[t.pnl <= 0]
    eq = np.array(equity_curve)
    peak = np.maximum.accumulate(eq)
    dd = ((eq - peak) / peak).min() * 100
    pf = wins.pnl.sum() / -loss.pnl.sum() if len(loss) and loss.pnl.sum() < 0 else float("inf")
    print(f"\n### {name}")
    print(f"Trades : {len(t)} | gagnants : {len(wins)/len(t)*100:.1f}% | profit factor : {pf:.2f}")
    print(f"Gain moyen : {wins.pnl.mean() if len(wins) else 0:+.2f}$ | perte moyenne : {loss.pnl.mean() if len(loss) else 0:+.2f}$ | pire trade : {t.pnl.min():+.2f}$")
    print(f"Esperance / trade : {t.pnl.mean():+.2f}$ ({t.pnl.mean()/start*100:+.3f}% du capital de depart)")
    print(f"Capital : {start:.0f}$ -> {eq[-1]:.2f}$ ({(eq[-1]/start-1)*100:+.1f}%) | drawdown max : {dd:.1f}%")
    if "R" in t:
        print(f"R moyen par trade : {t.R.mean():+.3f}R")
    print("Sorties :", t.why.value_counts().to_dict())
    print(f"Periode : {unit}")


# ---------------- A) Don Vo ----------------
def backtest_don(m5, h1):
    h4 = h1.resample("4h").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()
    h1_hi, h1_lo = confirmed_swings(h1)
    h4_hi, h4_lo = confirmed_swings(h4)
    st = {"equity": D.START_EQUITY, "trades": []}
    pos, touched, curve, ctx_hour = None, set(), [D.START_EQUITY], None
    for t, bar in m5.iterrows():
        hour = t.floor("1h")
        if hour != ctx_hour:  # contexte recalcule a chaque heure avec les seuls swings confirmes
            ctx_hour = hour
            hi4 = [p for c, p in h4_hi if c <= hour]
            lo4 = [p for c, p in h4_lo if c <= hour]
            bias = "neutre"
            if len(hi4) >= 2 and len(lo4) >= 2:
                if hi4[-1] < hi4[-2] and lo4[-1] < lo4[-2]:
                    bias = "baissier"
                elif hi4[-1] > hi4[-2] and lo4[-1] > lo4[-2]:
                    bias = "haussier"
            win = hour - pd.Timedelta(days=14)
            res = D.merge([p for c, p in h1_hi if win <= c <= hour])
            sup = D.merge([p for c, p in h1_lo if win <= c <= hour])
            if t.hour == 0 and t.minute < 5:
                touched = set()
        if pos:
            log = []
            pos = D.manage(pos, bar, st, log)
            if pos is None:
                curve.append(st["equity"])
            continue
        o = float(bar["Open"])
        if bias in ("baissier", "neutre"):
            for z in res:
                if o < z <= bar["High"] and z not in touched:
                    touched.add(z)
                    above = [h for h in hi4 if h > z]
                    sl = min(max((min(above) if above else z + D.SL_MAX) + 1, z + D.SL_MIN), z + D.SL_MAX)
                    pos = {"dir": "sell", "entry": z, "sl": round(sl, 2), "time": str(t), "risk": sl - z}
                    break
        if not pos and bias in ("haussier", "neutre"):
            for z in sorted(sup, reverse=True):
                if bar["Low"] <= z < o and z not in touched:
                    touched.add(z)
                    below = [l for l in lo4 if l < z]
                    sl = max(min((max(below) if below else z - D.SL_MAX) - 1, z - D.SL_MIN), z - D.SL_MAX)
                    pos = {"dir": "buy", "entry": z, "sl": round(sl, 2), "time": str(t), "risk": z - sl}
                    break
        if pos:
            # bougie d'entree : on ignore l'extreme favorable (il a pu se produire AVANT la touche
            # de la zone) ; on ne retient que le stop et la cloture de la bougie
            entry_bar = bar.copy()
            if pos["dir"] == "sell":
                entry_bar["Low"] = max(bar["Close"], bar["Low"]) if bar["Close"] < pos["entry"] else pos["entry"]
            else:
                entry_bar["High"] = min(bar["Close"], bar["High"]) if bar["Close"] > pos["entry"] else pos["entry"]
            log = []
            pos = D.manage(pos, entry_bar, st, log)
            if pos is None:
                curve.append(st["equity"])
    for tr in st["trades"]:
        tr["R"] = tr["pnl"] / (tr["risk"] * D.OZ)
    return st["trades"], curve


# ---------------- B) R1 sweep du range asiatique ----------------
def backtest_r1(m5, h1, start=1000.0, risk_pct=0.01, min_asia=60):
    ema = h1["Close"].ewm(span=50, adjust=False).mean()
    ema_prev = ema.shift(1)  # EMA de la derniere bougie 1H cloturee
    tr = pd.concat([m5.High - m5.Low, (m5.High - m5.Close.shift()).abs(), (m5.Low - m5.Close.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean()
    eq, trades, curve = start, [], [start]
    for day, d in m5.groupby(m5.index.date):
        asia = d[d.index.hour < 7]
        if len(asia) < min_asia:
            continue
        rh, rl = asia.High.max(), asia.Low.min()
        pos, used = None, set()
        for t, b in d[d.index.hour >= 7].iterrows():
            win = "L" if 7 <= t.hour < 10 else ("NY" if 13 <= t.hour < 16 else None)
            if pos:
                d_ = pos["d"]
                if (b.Low <= pos["sl"]) if d_ == 1 else (b.High >= pos["sl"]):
                    px, why = pos["sl"], "stop" if not pos["part"] else "BE"
                elif not pos["part"] and ((b.High >= pos["tp1"]) if d_ == 1 else (b.Low <= pos["tp1"])):
                    pos["pnl"] += (d_ * (pos["tp1"] - pos["e"]) - SPREAD) * pos["oz"] * 0.75
                    pos.update(part=True, sl=pos["e"], oz=pos["oz"] * 0.25)
                    continue
                elif pos["part"] and ((b.High >= pos["tp2"]) if d_ == 1 else (b.Low <= pos["tp2"])):
                    px, why = pos["tp2"], "3R"
                elif t.hour >= 20:
                    px, why = b.Close, "temps"
                else:
                    continue
                pnl = pos["pnl"] + (d_ * (px - pos["e"]) - (0 if pos["part"] else SPREAD)) * pos["oz"]
                eq += pnl
                trades.append({"time": pos["t"], "pnl": round(pnl, 2), "why": why, "R": pnl / pos["riskusd"]})
                curve.append(eq)
                pos = None
                continue
            if win is None or win in used or np.isnan(atr.get(t, np.nan)):
                continue
            h = t.floor("1h")
            if h not in ema_prev.index or np.isnan(ema_prev[h]):
                continue
            above = h1["Close"].shift(1).get(h, np.nan) > ema_prev[h]
            body = abs(b.Close - b.Open) / max(b.High - b.Low, 1e-9)
            if not above and b.High > rh and b.Close < rh and b.Close < b.Open and body >= 0.5:
                e, sl = b.Close, b.High + 0.25 * atr[t]
                d_ = -1
            elif above and b.Low < rl and b.Close > rl and b.Close > b.Open and body >= 0.5:
                e, sl = b.Close, b.Low - 0.25 * atr[t]
                d_ = 1
            else:
                continue
            r = abs(e - sl)
            riskusd = eq * risk_pct
            oz = riskusd / r
            used.add(win)
            pos = {"d": d_, "e": e, "sl": sl, "tp1": e + d_ * 1.5 * r, "tp2": e + d_ * 3 * r,
                   "oz": oz, "part": False, "pnl": 0.0, "t": str(t), "riskusd": riskusd}
    return trades, curve


if __name__ == "__main__":
    m5, h1 = load(sys.argv[1]), load(sys.argv[2])
    # 1H depuis le fichier 1H pour le contexte (plus long historique), 5m pour l'execution
    period = f"{m5.index[0]:%Y-%m-%d} -> {m5.index[-1]:%Y-%m-%d} ({len(set(m5.index.date))} jours, bougies 5m)"
    ta, ca = backtest_don(m5, h1)
    stats("A) Don Vo — wick entries, 0.06 lot / 1000$", ta, D.START_EQUITY, ca, period)
    tb, cb = backtest_r1(m5, h1)
    stats("B) R1 — sweep du range asiatique, risque 1%", tb, 1000.0, cb, period)
