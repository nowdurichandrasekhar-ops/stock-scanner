"""Daily Fyers login. Run once per day (tokens expire ~06:30 IST). Secrets come from
environment variables; the token is stored in .secrets/ (git-ignored, owner-only)."""
import json, os, sys, urllib.parse
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TOKEN_FILE = Path(".secrets/fyers_token.json")


def load_token(now=None):
    """Tokens expire about 06:30 IST, so a token is valid only if issued after the latest 06:30."""
    try:
        t = json.loads(TOKEN_FILE.read_text())
        issued = datetime.fromisoformat(t["issued_at"])
    except (OSError, ValueError, KeyError):
        sys.exit("STOPPED: no Fyers token. Run: python src/fyers_login.py")
    now = now or datetime.now(ZoneInfo("Asia/Kolkata"))
    boundary = now.replace(hour=6, minute=30, second=0, microsecond=0)
    if now < boundary:
        boundary -= timedelta(days=1)
    if issued < boundary:
        sys.exit("STOPPED: Fyers token has expired. Run: python src/fyers_login.py")
    return t["access_token"]


def main():
    from fyers_apiv3 import fyersModel
    try:
        app, secret = os.environ["FYERS_APP_ID"], os.environ["FYERS_SECRET_ID"]
    except KeyError as e:
        sys.exit(f"STOPPED: environment variable {e} is not set (add it as a Codespaces secret)")
    redirect = os.environ.get("FYERS_REDIRECT_URI", "https://127.0.0.1/")
    session = fyersModel.SessionModel(client_id=app, secret_key=secret, redirect_uri=redirect,
                                      response_type="code", grant_type="authorization_code")
    print("Open this link, log in to Fyers, then copy the full address you land on:\n")
    print(session.generate_authcode(), "\n")
    landed = input("Paste the address here: ").strip()
    code = urllib.parse.parse_qs(urllib.parse.urlparse(landed).query).get("auth_code", [""])[0]
    if not code:
        sys.exit("STOPPED: no auth_code in that address")
    session.set_token(code)
    resp = session.generate_token()
    if resp.get("s") != "ok" or "access_token" not in resp:
        sys.exit(f"STOPPED: Fyers refused the login ({resp.get('message', 'no message')})")
    TOKEN_FILE.parent.mkdir(exist_ok=True)
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"access_token": resp["access_token"],
                   "issued_at": datetime.now(ZoneInfo("Asia/Kolkata")).isoformat()}, f)
    print("Logged in. Token saved (not printed).")


if __name__ == "__main__":
    main()
