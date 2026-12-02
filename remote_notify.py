"""
Envoi des alertes hors du PC : Gmail (SMTP + mot de passe d'application) et WhatsApp (CallMeBot).
Configuration dans ~/.config/gold-notify.env (chmod 600), cles facultatives :
  GMAIL_USER=adresse@gmail.com
  GMAIL_APP_PASSWORD=xxxxxxxxxxxxxxxx      # https://myaccount.google.com/apppasswords
  GMAIL_TO=adresse@gmail.com               # par defaut GMAIL_USER
  WHATSAPP_PHONE=+228XXXXXXXX
  WHATSAPP_APIKEY=123456                   # recue de CallMeBot, voir https://www.callmebot.com/blog/free-api-whatsapp-messages/
  TELEGRAM_BOT_TOKEN=123:ABC               # bot cree avec @BotFather
  TELEGRAM_CHAT_ID=123456789               # ton id (envoie /start au bot puis getUpdates)
Les variables d'environnement du meme nom (secrets GitHub Actions dans le cloud) priment sur le fichier.
Un canal sans configuration est ignore. Test : uv run python remote_notify.py
"""
import os
import smtplib
import urllib.parse
import urllib.request
from email.message import EmailMessage

CONF = os.path.expanduser("~/.config/gold-notify.env")
KEYS = ("GMAIL_USER", "GMAIL_APP_PASSWORD", "GMAIL_TO", "WHATSAPP_PHONE", "WHATSAPP_APIKEY",
        "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")


def _conf():
    c = {}
    if os.path.exists(CONF):
        for line in open(CONF):
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                c[k.strip()] = v.strip().strip('"')
    for k in KEYS:
        if os.environ.get(k):
            c[k] = os.environ[k]
    return c


def send(title, body):
    """Envoie sur tous les canaux configures ; renvoie la liste des canaux reussis."""
    c, ok = _conf(), []
    if c.get("GMAIL_USER") and c.get("GMAIL_APP_PASSWORD"):
        try:
            m = EmailMessage()
            m["Subject"], m["From"] = title, c["GMAIL_USER"]
            m["To"] = c.get("GMAIL_TO", c["GMAIL_USER"])
            m.set_content(body)
            with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as s:
                s.login(c["GMAIL_USER"], c["GMAIL_APP_PASSWORD"].replace(" ", ""))
                s.send_message(m)
            ok.append("gmail")
        except Exception as e:
            print(f"  [gmail] echec : {e}")
    if c.get("WHATSAPP_PHONE") and c.get("WHATSAPP_APIKEY"):
        try:
            q = urllib.parse.urlencode({"phone": c["WHATSAPP_PHONE"], "text": f"*{title}*\n{body}",
                                        "apikey": c["WHATSAPP_APIKEY"]})
            urllib.request.urlopen(f"https://api.callmebot.com/whatsapp.php?{q}", timeout=20).read()
            ok.append("whatsapp")
        except Exception as e:
            print(f"  [whatsapp] echec : {e}")
    if c.get("TELEGRAM_BOT_TOKEN") and c.get("TELEGRAM_CHAT_ID"):
        try:
            data = urllib.parse.urlencode({"chat_id": c["TELEGRAM_CHAT_ID"],
                                           "text": f"{title}\n{body}"[:4000]}).encode()
            urllib.request.urlopen(f"https://api.telegram.org/bot{c['TELEGRAM_BOT_TOKEN']}/sendMessage",
                                   data=data, timeout=20).read()
            ok.append("telegram")
        except Exception as e:
            print(f"  [telegram] echec : {type(e).__name__}")
    return ok


if __name__ == "__main__":
    print("canaux OK :", send("Or NY (paper) — test", "Si tu lis ceci, les alertes fonctionnent.") or "aucun")
