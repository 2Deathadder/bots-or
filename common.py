"""
Outils partages par les bots (PC ou cloud) :
- fetch()      : bougies Yahoo avec nouvelles tentatives (429 / 5xx / coupure reseau).
- load_state() / save_state() : etat JSON ecrit de facon atomique (fichier temporaire puis
  os.replace) : une coupure en pleine ecriture ne corrompt plus state.json.
- alert()      : notification de bureau si une session graphique existe, et envoi distant
  (Gmail / WhatsApp / Telegram, voir remote_notify.py) si REMOTE_ALL=1 ou remote=True.
"""
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

import pandas as pd

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) paper-trading-bot"}
HOSTS = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")


def fetch(symbol, interval, rng, tries=4):
    """Bougies OHLC (index UTC) de Yahoo ; essaie query1 puis query2, avec attente croissante."""
    last = None
    for i in range(tries):
        host = HOSTS[i % len(HOSTS)]
        url = f"https://{host}/v8/finance/chart/{symbol}?range={rng}&interval={interval}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
                res = json.load(r)["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            df = pd.DataFrame({"t": res["timestamp"], "Open": q["open"], "High": q["high"],
                               "Low": q["low"], "Close": q["close"]}).dropna()
            if df.empty:
                raise ValueError("reponse Yahoo vide")
            df["t"] = pd.to_datetime(df["t"], unit="s", utc=True)
            return df.set_index("t")
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError) as e:
            last = e
            if isinstance(e, urllib.error.HTTPError) and e.code in (400, 404):
                break
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"Yahoo injoignable pour {symbol} {interval}/{rng} : {last}")


def load_state(path, default):
    if not os.path.exists(path):
        return default
    with open(path) as f:
        return json.load(f)


def save_state(path, st):
    d = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".state-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(st, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def desktop(title, body):
    if not shutil.which("notify-send"):
        return
    env = dict(os.environ)
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path=/run/user/{os.getuid()}/bus")
    subprocess.run(["notify-send", "-u", "critical", title, body], env=env,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def alert(title, body, remote=False):
    """Bureau si possible ; distant si remote=True ou REMOTE_ALL=1 (mode cloud)."""
    desktop(title, body)
    if remote or os.environ.get("REMOTE_ALL") == "1":
        from remote_notify import send
        ok = send(title, body)
        print("  envoye :", ", ".join(ok) if ok else "aucun canal")
        return ok
    return []
