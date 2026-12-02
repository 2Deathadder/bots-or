# Faire tourner le bot or Don Vo PC éteint

Seul **Don Vo** est actif. Les bots range asiatique, fenêtre NY et BTC sont désactivés (moins
rentables) : leur code et leur état restent sur le disque pour l'historique, mais leurs timers
ne tournent plus. `asia_state.json` et `ny_state.json` sont donc figés.

## Solution retenue : GitHub Actions (gratuit, prête)
`cloud/deploy.sh public` (ou `private`) : crée le dépôt `bots-or`, envoie les secrets d'alerte
depuis `~/.config/gold-notify.env`, coupe les timers du PC et installe `trading-sync.timer`
(git pull toutes les 15 min) pour que Jarvis voie l'état à jour.
Retour arrière : `cloud/deploy.sh retour` (relance le timer or ; le BTC reste coupé).

Identité git : le commit initial a besoin d'un `user.name`. S'il n'est pas configuré, le fournir
par variables d'environnement plutôt qu'en modifiant la config git :
`GIT_AUTHOR_NAME=bots-or GIT_AUTHOR_EMAIL=bots-or@users.noreply.github.com GIT_COMMITTER_NAME=bots-or GIT_COMMITTER_EMAIL=bots-or@users.noreply.github.com bash cloud/deploy.sh public`

- Public : minutes illimitées, passage toutes les 5 min. Les états de comptes **virtuels** sont visibles ; les secrets restent chiffrés.
- Privé : 2000 min/mois gratuites → passage toutes les 20 min (aucun trade perdu : les bots rattrapent les bougies manquées, seule l'alerte arrive plus tard).
- Le planificateur GitHub peut retarder de 5-15 min : sans effet sur les résultats, même raison.
- Alertes : plus de notification bureau dans le cloud → Gmail (configuré), WhatsApp CallMeBot (clé à remplir), Telegram (ajouter `TELEGRAM_BOT_TOKEN` et `TELEGRAM_CHAT_ID`, conseillé : gratuit et instantané).
- Risque : Yahoo peut limiter les IP des serveurs GitHub (erreur 429). `common.fetch` réessaie sur query1/query2 ; si ça persiste, une alerte « erreur » est envoyée.

## Alternatives
- VPS gratuit (Oracle Cloud Always Free, ARM 4 cœurs/24 Go) : copier le dossier + les mêmes timers systemd. Idéal pour tout héberger (bots, et à terme le serveur Jarvis), mais inscription avec carte bancaire.
- Téléphone Android + Termux + termux-job-scheduler : gratuit, mais le téléphone doit rester allumé et connecté.
