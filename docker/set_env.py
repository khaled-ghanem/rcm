"""Set the site's booking settings of a Teriaq .env from standard input (never from the command line).

    grep -E '^RCM_(GOOGLE|PAYPAL|BOOKING)_' .env | python3 set_env.py ~/teriaq/.env

Each input line is NAME=value. Only the public site's settings are taken (Google Calendar, PayPal, Paymob, the booking hours
and fee, the contact address, the LinkedIn link and the WhatsApp number); any other line is refused, so this never changes the platform's
secrets. The .env keeps mode 600, values are never printed, and the other lines stay as they were.
`make demo-booking-keys` sends them here from this laptop's .env.
"""

import os
import re
import sys
from pathlib import Path

ALLOWED = re.compile(r"^RCM_(GOOGLE_[A-Z_]+|PAYPAL_[A-Z_]+|PAYMOB_[A-Z_]+|BOOKING_[A-Z_]+|CONTACT_EMAIL|SUPPORT_EMAIL|SITE_URL|SITE_LINKEDIN_URL|SITE_WHATSAPP|OWNER_EMAIL)$")


def main() -> int:
    env = Path(sys.argv[1]).expanduser()
    values: dict[str, str] = {}
    for raw in sys.stdin.read().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.partition("=")
        if not sep or not ALLOWED.match(name.strip()):
            print(f"refused: {name.strip() or line[:20]} (only the site's booking settings)", file=sys.stderr)
            return 2
        values[name.strip()] = value.strip()
    if not values:
        print("nothing to set: no RCM_GOOGLE_* / RCM_PAYPAL_* / RCM_BOOKING_* lines given", file=sys.stderr)
        return 2
    lines = env.read_text().splitlines() if env.exists() else []
    kept = [line for line in lines if line.split("=", 1)[0].strip() not in values]
    env.write_text("\n".join([*kept, *(f"{k}={v}" for k, v in values.items())]) + "\n")
    os.chmod(env, 0o600)
    print(f"{env}: set {', '.join(sorted(values))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
