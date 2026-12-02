"""
Paper trading (compte virtuel, aucun broker) de la methode "wick entries" de Don Vo (DonOversees),
extraite du transcript de son live EPISODE 23 (2026-10-08). Version mecanisee :

- Zones support/resistance = swing highs/lows 1H ("looking left"), regroupees a +-ZONE_MERGE $.
- Biais = structure 4H : plus hauts ET plus bas descendants -> baissier ; montants -> haussier.
- Wick entry : biais baissier + une bougie 5m touche une resistance (premiere touche) -> vente au
  niveau de la zone. Miroir en haussier sur un support.
- SL au-dessus/en-dessous de la structure 4H (dernier swing 4H), borne entre SL_MIN et SL_MAX $.
- Gestion comme en live : break-even a +BE_AT $, trail a TRAIL_DIST $ apres +TRAIL_AT $, TP a +TP $.
- Taille fixe 0.06 lot (6 oz -> 6 $ par $ de mouvement) sur un compte de 1000 $, comme lui.

Donnees : contrat a terme GC=F (Yahoo), proche mais pas identique au spot XAUUSD de son broker.
Usage : uv run --with pandas python don_paper.py   (relance toutes les 5 min par le timer systemd)
"""
import os
from datetime import datetime, timezone

import pandas as pd

import common

SYMBOL = "GC%3DF"
STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state.json")

START_EQUITY = 1000.0
OZ = 6.0               # 0.06 lot
ZONE_MERGE = 3.0       # $ : deux swings a moins de 3 $ = meme zone
SL_MIN, SL_MAX = 8.0, 15.0   # 2026-11-02 : etait 40 (pire trade -241 $)
TP = 10.0              # 2026-11-02 : etait 6 (backtest SL15+TP10 : PF 1,21)
BE_AT = 1.5            # ~15 pips -> stop a l'entree
TRAIL_AT, TRAIL_DIST = 2.5, 1.5
SPREAD = 0.3           # cout aller-retour approximatif en $


def fetch(interval, rng):
    return common.fetch(SYMBOL, interval, rng)


def swings(df, n=2):
    hi, lo = [], []
    for i in range(n, len(df) - n):
        w = df.iloc[i - n:i + n + 1]
        if df["High"].iloc[i] == w["High"].max():
            hi.append(float(df["High"].iloc[i]))
        if df["Low"].iloc[i] == w["Low"].min():
            lo.append(float(df["Low"].iloc[i]))
    return hi, lo


def merge(levels):
    out = []
    for lv in sorted(levels):
        if out and lv - out[-1][-1] <= ZONE_MERGE:
            out[-1].append(lv)
        else:
            out.append([lv])
    return [round(sum(c) / len(c), 2) for c in out]


def context():
    h1 = fetch("60m", "1mo")
    h4 = h1.resample("4h").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()
    hi4, lo4 = swings(h4)
    bias = "neutre"
    if len(hi4) >= 2 and len(lo4) >= 2:
        if hi4[-1] < hi4[-2] and lo4[-1] < lo4[-2]:
            bias = "baissier"
        elif hi4[-1] > hi4[-2] and lo4[-1] > lo4[-2]:
            bias = "haussier"
    hi1, lo1 = swings(h1.iloc[-24 * 10:])
    return bias, merge(hi1), merge(lo1), hi4, lo4


def notify(title, body):
    common.alert(title, body)


def manage(pos, bar, st, log):
    d = 1 if pos["dir"] == "buy" else -1
    fav = (bar["High"] - pos["entry"]) if d == 1 else (pos["entry"] - bar["Low"])
    adv_hit = bar["Low"] <= pos["sl"] if d == 1 else bar["High"] >= pos["sl"]
    if adv_hit:  # prudence : si SL et TP dans la meme bougie, on compte le SL
        return close(pos, pos["sl"], "stop", st, log)
    if fav >= TP:
        return close(pos, pos["entry"] + d * TP, "TP", st, log)
    if fav >= BE_AT and d * (pos["sl"] - pos["entry"]) < 0:
        pos["sl"] = pos["entry"]
        log.append(f"Break-even : stop deplace a l'entree {pos['entry']:.2f}")
    if fav >= TRAIL_AT:
        new = pos["entry"] + d * (fav - TRAIL_DIST)
        if d * (new - pos["sl"]) > 0:
            pos["sl"] = round(new, 2)
    return pos


def close(pos, price, why, st, log):
    d = 1 if pos["dir"] == "buy" else -1
    pnl = round((d * (price - pos["entry"]) - SPREAD) * OZ, 2)
    st["equity"] = round(st["equity"] + pnl, 2)
    st["trades"].append({**pos, "exit": round(price, 2), "why": why, "pnl": pnl})
    log.append(f"CLOTURE {pos['dir'].upper()} ({why}) a {price:.2f} -> {pnl:+.2f} $ | equity {st['equity']:.2f} $")
    return None


def main():
    st = common.load_state(STATE, {
        "equity": START_EQUITY, "pos": None, "trades": [], "last_bar": None, "touched": []})
    bias, res, sup, hi4, lo4 = context()
    m5 = fetch("5m", "5d")
    m5 = m5.iloc[:-1]  # bougie en cours exclue
    if st["last_bar"] is None:
        st["last_bar"] = str(m5.index[-1])
    new = m5[m5.index > pd.Timestamp(st["last_bar"])]
    log = []
    for t, bar in new.iterrows():
        if st["pos"]:
            st["pos"] = manage(st["pos"], bar, st, log)
            continue
        price_prev = float(bar["Open"])
        if bias in ("baissier", "neutre"):
            for z in res:
                if price_prev < z <= bar["High"] and z not in st["touched"]:
                    st["touched"].append(z)
                    above = [h for h in hi4 if h > z]
                    sl = min(max((min(above) if above else z + SL_MAX) + 1, z + SL_MIN), z + SL_MAX)
                    st["pos"] = {"dir": "sell", "entry": z, "sl": round(sl, 2), "time": str(t), "bias": bias}
                    log.append(f"WICK ENTRY SELL a {z:.2f} (resistance 1H), SL {sl:.2f}, TP {z - TP:.2f}, biais {bias}")
                    break
        if not st["pos"] and bias in ("haussier", "neutre"):
            for z in sorted(sup, reverse=True):
                if bar["Low"] <= z < price_prev and z not in st["touched"]:
                    st["touched"].append(z)
                    below = [l for l in lo4 if l < z]
                    sl = max(min((max(below) if below else z - SL_MAX) - 1, z - SL_MIN), z - SL_MAX)
                    st["pos"] = {"dir": "buy", "entry": z, "sl": round(sl, 2), "time": str(t), "bias": bias}
                    log.append(f"WICK ENTRY BUY a {z:.2f} (support 1H), SL {sl:.2f}, TP {z + TP:.2f}, biais {bias}")
                    break
        if st["pos"]:
            # bougie d'entree : l'extreme favorable a pu se produire avant la touche -> ignore
            eb = bar.copy()
            if st["pos"]["dir"] == "sell":
                eb["Low"] = min(bar["Close"], st["pos"]["entry"])
            else:
                eb["High"] = max(bar["Close"], st["pos"]["entry"])
            st["pos"] = manage(st["pos"], eb, st, log)
    if len(new):
        st["last_bar"] = str(new.index[-1])
    st["touched"] = st["touched"][-50:]
    common.save_state(STATE, st)

    last = float(m5["Close"].iloc[-1])
    now = datetime.now(timezone.utc).strftime("%H:%M UTC")
    print(f"=== Or (GC=F) {last:.2f} — {now} — biais 4H {bias} ===")
    print("Resistances proches :", [z for z in res if z > last][:3], "| Supports proches :", [z for z in sup if z < last][-3:][::-1])
    for l in log:
        print("  " + l)
    p = st["pos"]
    print(f"Equity {st['equity']:.2f} $ | trades {len(st['trades'])} | position : "
          + (f"{p['dir'].upper()} {p['entry']:.2f}, SL {p['sl']:.2f}" if p else "aucune"))
    if log:
        notify("🥇 Or — méthode Don Vo (paper)", "\n".join(log))


if __name__ == "__main__":
    main()
