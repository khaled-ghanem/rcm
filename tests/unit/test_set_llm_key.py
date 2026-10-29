import stat
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "docker" / "set_llm_key.py"


def run(env: Path, provider: str, key: str):
    return subprocess.run([sys.executable, str(SCRIPT), str(env)], input=f"{provider}\n{key}\n", text=True,
                          capture_output=True)


def test_the_key_is_set_from_stdin_never_printed_and_the_file_stays_private(tmp_path):
    env = tmp_path / ".env"
    env.write_text("RCM_JWT_SECRET=keep-me\nRCM_LLM_PROVIDER=anthropic\nRCM_GEMINI_API_KEY=\n")
    res = run(env, "gemini", "AIza-test-key-123")
    assert res.returncode == 0 and "AIza" not in res.stdout + res.stderr
    lines = env.read_text().splitlines()
    assert "RCM_JWT_SECRET=keep-me" in lines and "RCM_LLM_PROVIDER=gemini" in lines
    assert "RCM_GEMINI_API_KEY=AIza-test-key-123" in lines and lines.count("RCM_LLM_PROVIDER=gemini") == 1
    assert stat.S_IMODE(env.stat().st_mode) == 0o600


def test_an_empty_key_or_an_unknown_provider_changes_nothing(tmp_path):
    env = tmp_path / ".env"
    env.write_text("RCM_LLM_PROVIDER=local_qwen\n")
    assert run(env, "gemini", "").returncode == 2
    assert run(env, "openai", "x").returncode == 2
    assert env.read_text() == "RCM_LLM_PROVIDER=local_qwen\n"
    assert run(env, "none", "").returncode == 0 and "RCM_LLM_PROVIDER=none" in env.read_text()


ENV_SCRIPT = Path(__file__).resolve().parents[2] / "docker" / "set_env.py"


def test_the_booking_settings_are_set_from_stdin_and_nothing_else_is_accepted(tmp_path):
    env = tmp_path / ".env"
    env.write_text("RCM_JWT_SECRET=keep-me\nRCM_PAYPAL_ENV=sandbox\n")
    given = "RCM_GOOGLE_REFRESH_TOKEN=1//secret-token\nRCM_PAYPAL_ENV=live\nRCM_BOOKING_FEE_USD=50\n"
    res = subprocess.run([sys.executable, str(ENV_SCRIPT), str(env)], input=given, text=True, capture_output=True)
    assert res.returncode == 0 and "secret-token" not in res.stdout + res.stderr
    lines = env.read_text().splitlines()
    assert "RCM_JWT_SECRET=keep-me" in lines and "RCM_PAYPAL_ENV=live" in lines and "RCM_PAYPAL_ENV=sandbox" not in lines
    assert "RCM_GOOGLE_REFRESH_TOKEN=1//secret-token" in lines and stat.S_IMODE(env.stat().st_mode) == 0o600
    before = env.read_text()
    refused = subprocess.run([sys.executable, str(ENV_SCRIPT), str(env)], input="RCM_JWT_SECRET=stolen\n", text=True,
                             capture_output=True)
    assert refused.returncode == 2 and env.read_text() == before  # never the platform's secrets
