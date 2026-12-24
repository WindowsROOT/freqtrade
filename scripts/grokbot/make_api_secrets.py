"""Create user_data/config.grokbot.secrets.json (gitignored) with fresh FreqUI / API secrets.

  python -I scripts/grokbot/make_api_secrets.py            # refuses to overwrite
  python -I scripts/grokbot/make_api_secrets.py --rotate   # new secrets, old logins stop working

Nothing is printed except the file path.  The file is loaded by user_data/config.grokbot.json
through "add_config_files".  It holds no exchange key - only the local web login.
"""
import json
import os
import secrets
import sys

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "user_data",
                    "config.grokbot.secrets.json")


def main():
    path = os.path.normpath(PATH)
    if os.path.exists(path) and "--rotate" not in sys.argv:
        sys.exit("exists, not overwritten (use --rotate): " + path)
    data = {"api_server": {"username": "grokbot",
                           "password": secrets.token_urlsafe(24),
                           "jwt_secret_key": secrets.token_hex(32),
                           "ws_token": secrets.token_urlsafe(32)}}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=4)
        f.write("\n")
    os.chmod(path, 0o600)
    print("written (mode 600): " + path)


if __name__ == "__main__":
    main()
