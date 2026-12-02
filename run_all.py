"""
Lance les bots or actifs l'un apres l'autre, chacun isole : l'echec de l'un (Yahoo en panne, bug)
n'empeche pas les autres de tourner, et l'erreur est notifiee (bureau + distant).
Seul Don Vo est actif ; asia_paper et ny_paper sont desactives (moins rentables), leur code et
leur etat sont conserves sur le disque pour l'historique et une reactivation eventuelle.
Sortie de chaque bot dans son journal (live.log) sur le PC ; sur stdout dans le cloud.
Usage : uv run --with pandas python run_all.py     (systemd sur le PC, GitHub Actions dans le cloud)
Code retour 1 si au moins un bot a echoue.
"""
import contextlib
import os
import sys
import traceback
from datetime import datetime, timezone

import common

HERE = os.path.dirname(os.path.abspath(__file__))
BOTS = [("don_paper", "live.log", "Or Don Vo")]
CLOUD = os.environ.get("GITHUB_ACTIONS") == "true"


def main():
    os.chdir(HERE)
    sys.path.insert(0, HERE)
    failed = []
    for mod, logname, label in BOTS:
        out = sys.stdout if CLOUD else open(os.path.join(HERE, logname), "a")
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                try:
                    __import__(mod).main()
                except Exception:
                    traceback.print_exc()
                    failed.append((label, logname, traceback.format_exc(limit=2).strip().splitlines()[-1]))
        finally:
            if out is not sys.stdout:
                out.close()
    for label, logname, err in failed:
        common.alert(f"{label} : erreur", f"{err}\n(voir {logname})", remote=CLOUD)
    print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC — {len(BOTS) - len(failed)}/{len(BOTS)} bots OK")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
