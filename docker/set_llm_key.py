"""Set the external language model of a Teriaq .env from standard input (never from the command line).

    printf '%s\n%s\n' gemini "$KEY" | python3 set_llm_key.py ~/teriaq-demo/.env

Line 1: the provider (gemini | anthropic | none); line 2: its API key. The .env keeps mode 600, the key is never
printed, and the other lines stay as they were. `make demo-llm-key` / `make server-llm-key` / `make local-llm-key`
ask for both (the key hidden) and send them here.
"""

import os
import sys
from pathlib import Path

KEYS = {"gemini": "RCM_GEMINI_API_KEY", "anthropic": "RCM_ANTHROPIC_API_KEY"}


def main() -> int:
    env = Path(sys.argv[1]).expanduser()
    provider = sys.stdin.readline().strip().lower() or "gemini"
    key = sys.stdin.readline().strip()
    if provider not in (*KEYS, "none"):
        print("the provider is gemini, anthropic or none", file=sys.stderr)
        return 2
    if provider != "none" and not key:
        print("no key given: nothing changed", file=sys.stderr)
        return 2
    lines = env.read_text().splitlines() if env.exists() else []
    values = {"RCM_LLM_PROVIDER": provider}
    if provider in KEYS:
        values[KEYS[provider]] = key
    kept = [line for line in lines if line.split("=", 1)[0] not in values]
    env.write_text("\n".join([*kept, *(f"{k}={v}" for k, v in values.items())]) + "\n")
    os.chmod(env, 0o600)
    print(f"{env}: model provider {provider}" + (", key saved" if provider in KEYS else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
