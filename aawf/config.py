"""Small, literal .env reader. Never execute, interpolate, or print its contents."""
import os
import re
from pathlib import Path

from .models import positive

SETTINGS = ("GROQ_API_KEY", "ANTHROPIC_API_KEY", "XAI_API_KEY", "OPENAI_API_KEY", "AAWF_MODEL", "AAWF_INPUT_PRICE", "AAWF_OUTPUT_PRICE", "AAWF_REASONING_EFFORT",
            "AAWF_REQUEST_TIMEOUT", "BRAVE_SEARCH_API_KEY", "AAWF_BRAVE_COST_PER_SEARCH")


def request_timeout(value):
    try:
        if isinstance(value, bool): raise ValueError()
        seconds = float(value)
        positive(seconds, 'request timeout')
        if seconds > 300: raise ValueError()
    except (ValueError, TypeError):
        raise ValueError('Request timeout must be a finite number above 0 and at most 300 seconds') from None
    return seconds


def brave_settings(env_file=None):
    settings = read_env(env_file or Path('.env'), required=env_file is not None)
    settings.update({k: os.environ[k] for k in ('BRAVE_SEARCH_API_KEY', 'AAWF_BRAVE_COST_PER_SEARCH') if k in os.environ})
    key = settings.get('BRAVE_SEARCH_API_KEY', '').strip()
    if not key:
        return None
    if not key.isascii() or any(c.isspace() or ord(c) < 33 or ord(c) == 127 for c in key):
        raise ValueError('BRAVE_SEARCH_API_KEY must be a single ASCII token')
    try:
        cost = float(settings.get('AAWF_BRAVE_COST_PER_SEARCH') or '.005')
        positive(cost, 'AAWF_BRAVE_COST_PER_SEARCH')
    except ValueError:
        raise ValueError('Set a positive finite AAWF_BRAVE_COST_PER_SEARCH') from None
    return {'api_key': key, 'cost_per_search': cost}


def read_env(path: Path, required=False):
    if not path.exists() and not required:
        return {}
    if not path.is_file():
        raise ValueError("Environment file not found; check --env-file")
    result = {}
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except UnicodeError:
        raise ValueError("Environment file must be UTF-8 text") from None
    for line_number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, separator, value = line.partition("=")
        key, value = key.strip(), value.strip()
        error = f"Invalid .env syntax at line {line_number}; use KEY=value with single-line values"
        if not separator or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise ValueError(error)
        if value.startswith(("'", '"')):
            quote = value[0]
            end = value.find(quote, 1)
            if end < 0 or (value[end + 1:].strip() and not value[end + 1:].strip().startswith("#")):
                raise ValueError(error)
            value = value[1:end]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        if key in SETTINGS:
            if key in result:
                raise ValueError(f"Duplicate setting at .env line {line_number}")
            result[key] = value
    return result


def openai_settings(args):
    env_file = getattr(args, "env_file", None)
    settings = read_env(env_file or Path(".env"), required=env_file is not None)
    settings.update({key: os.environ[key] for key in SETTINGS if key in os.environ})
    model = args.model or settings.get("AAWF_MODEL")
    if args.model and settings.get("AAWF_MODEL") and args.model != settings["AAWF_MODEL"]:
        if args.input_price is None or args.output_price is None:
            raise ValueError("Changing the configured model requires both --input-price and --output-price")
    prices = []
    for value, key in ((args.input_price, "AAWF_INPUT_PRICE"), (args.output_price, "AAWF_OUTPUT_PRICE")):
        value = settings.get(key) if value is None else value
        if value is None or value == "":
            raise ValueError("Live OpenAI runs require --model, --input-price and --output-price, or AAWF_MODEL / AAWF_INPUT_PRICE / AAWF_OUTPUT_PRICE in .env")
        try:
            price = float(value)
            positive(price, key)  # Live prices must be positive; zero bypasses cost accounting.
        except (TypeError, ValueError):
            raise ValueError(f"{key} must be a positive finite number (USD per million tokens)") from None
        prices.append(price)
    if not model or not model.strip():
        raise ValueError("Set AAWF_MODEL in .env or pass --model")
    key = settings.get("OPENAI_API_KEY", "").strip()
    if not key or key.lower() in {"your-api-key", "your_api_key", "replace-me", "sk-your-key-here"}:
        raise ValueError("Set OPENAI_API_KEY in .env (or your environment), then rerun the command")
    if any(c.isspace() for c in key) or not key.isascii():
        raise ValueError("OPENAI_API_KEY must be a single ASCII value without whitespace")
    if key.startswith(('sk-ant-', 'gsk_', 'xai-')):
        raise ValueError("OPENAI_API_KEY appears to belong to another provider")
    result = {"model": model.strip(), "input_price": prices[0], "output_price": prices[1], "api_key": key}
    timeout = getattr(args, 'request_timeout', None)
    timeout = settings.get('AAWF_REQUEST_TIMEOUT') if timeout is None else timeout
    if timeout not in (None, ''):
        result['timeout'] = request_timeout(timeout)
    effort = getattr(args, "reasoning_effort", None)
    effort = settings.get("AAWF_REASONING_EFFORT") if effort is None else effort
    if effort:
        from .providers import REASONING_EFFORTS
        if effort not in REASONING_EFFORTS:
            raise ValueError("AAWF_REASONING_EFFORT must be a documented reasoning effort supported by the selected model")
        result["reasoning_effort"] = effort
    return result
