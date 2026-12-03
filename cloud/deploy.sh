#!/usr/bin/env bash
# Bascule le bot or Don Vo du PC vers GitHub Actions, pour qu'il tourne PC eteint.
#   cloud/deploy.sh public    -> depot public : minutes Actions illimitees, passage toutes les 5 min
#   cloud/deploy.sh private   -> depot prive : quota gratuit 2000 min/mois -> passage toutes les 20 min
#   cloud/deploy.sh retour    -> arrete le cloud, recupere l'etat et relance le timer or du PC
# Les secrets (Gmail, WhatsApp, Telegram) sont lus dans ~/.config/gold-notify.env et envoyes
# comme secrets GitHub chiffres (jamais commites). Un seul endroit doit tourner a la fois,
# sinon les deux etats divergent : le script coupe donc les timers locaux.
# Le timer BTC reste coupe dans tous les cas : bot desactive (moins rentable).
set -euo pipefail
MODE="${1:-}"
OWNER="$(gh api user -q .login)"
GOLD="$HOME/Work/gold-don-paper"
REPO_NAME=bots-or
ENVF="$HOME/.config/gold-notify.env"
KEYS="GMAIL_USER GMAIL_APP_PASSWORD GMAIL_TO WHATSAPP_PHONE WHATSAPP_APIKEY TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID"

if [ "$MODE" = retour ]; then
  gh workflow disable -R "$OWNER/$REPO_NAME" "$(ls "$GOLD"/.github/workflows | head -1)" || true
  git -C "$GOLD" pull -q --rebase
  systemctl --user disable --now trading-sync.timer 2>/dev/null || true
  systemctl --user enable --now gold-don-paper.timer
  echo "Retour sur le PC fait : timer or relance, workflow cloud desactive (BTC reste coupe)."; exit 0
fi
[ "$MODE" = public ] || [ "$MODE" = private ] || { sed -n 2,8p "$0"; exit 2; }

# 1. arret des timers locaux AVANT de publier l'etat (pas d'ecriture concurrente)
systemctl --user disable --now gold-don-paper.timer btc-paper-trade.timer
systemctl --user is-active -q gold-don-paper.service && sleep 30 || true

for d in "$GOLD"; do
  cd "$d"
  # mode prive : quota 2000 min/mois -> passages toutes les 20 min. Expression remplacee de facon generique :
  # ne depend plus de l'expression du mode public (sinon le sed ne matcherait plus et serait un no-op silencieux).
  [ "$MODE" = private ] && sed -i -E 's#cron: "[^"]*"#cron: "7-59/20 * * 1-5"#' .github/workflows/*.yml
  [ -d .git ] || git init -q -b main
  git add -A && git commit -qm "Bot de trading papier Don Vo : version cloud" || true
  if ! git remote get-url origin >/dev/null 2>&1; then
    gh repo create "$OWNER/$REPO_NAME" --"$MODE" --source . --remote origin --push \
      --description "Paper trading or Don Vo (compte virtuel) lance par GitHub Actions"
  else
    git push -q origin main
  fi
  # 2. secrets chiffres, valeurs passees par stdin (jamais affichees)
  for k in $KEYS; do
    # grep renvoie 1 si la cle est absente : neutralise pour ne pas tuer le script (pipefail + set -e)
    v="$( { grep -E "^$k=" "$ENVF" 2>/dev/null || true; } | head -1 | cut -d= -f2- | sed 's/^"//;s/"$//')"
    if [ -n "$v" ]; then
      printf %s "$v" | gh secret set "$k" -R "$OWNER/$REPO_NAME" >/dev/null && echo "secret $k -> $REPO_NAME"
    fi
  done
  gh workflow run -R "$OWNER/$REPO_NAME" "$(ls .github/workflows | head -1)" || true
done

# 3. le PC ne fait plus que recuperer l'etat (Jarvis et les outils locaux restent a jour)
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/trading-sync.service" <<UNIT
[Unit]
Description=Recupere l'etat des bots de trading depuis GitHub
After=network-online.target
[Service]
Type=oneshot
ExecStart=/bin/sh -c 'git -C $GOLD pull -q --rebase'
UNIT
cat > "$HOME/.config/systemd/user/trading-sync.timer" <<UNIT
[Unit]
Description=Synchro de l'etat des bots de trading toutes les 15 min
[Timer]
OnBootSec=2min
OnUnitActiveSec=15min
[Install]
WantedBy=timers.target
UNIT
systemctl --user daemon-reload && systemctl --user enable --now trading-sync.timer
echo "OK : Don Vo tourne sur GitHub ($MODE). Suivi : gh run list -R $OWNER/$REPO_NAME"
