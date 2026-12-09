# core/config.py
import json
import os

import yaml


def _project_root() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))


def is_beta_open() -> bool:
    """Single switch for the beta period: when STOXY_BETA_OPEN is set, every Pro /
    Pro+ feature gate is disabled and all users get full access.

    Beta plan: ship everything free, gather feedback, iterate, then enable paid
    tiers later by flipping this to false (no code changes). Rate limits and LLM
    cost caps stay enforced regardless. Frontend mirror: NEXT_PUBLIC_BETA_OPEN.
    """
    return os.getenv("STOXY_BETA_OPEN", "false").strip().lower() in {"true", "1", "yes"}


# Canonical NSE-500 universe file (config-driven; maintained by
# scripts/update_nse500_universe.py). The whole pre-training app scales to this.
_NSE500_PATH = os.path.join(_project_root(), "config", "nse500_symbols.json")


def _parse_chunk_spec(spec: str) -> tuple[int, int]:
    """Parse a 'K/M' chunk spec → (k, m), 1-based. Raises ValueError if invalid."""
    parts = str(spec).split("/")
    if len(parts) != 2:
        raise ValueError(f"Invalid chunk spec {spec!r}: expected 'K/M' (e.g. '2/5')")
    try:
        k, m = int(parts[0]), int(parts[1])
    except ValueError:
        raise ValueError(f"Invalid chunk spec {spec!r}: K and M must be integers")
    if m < 1 or k < 1 or k > m:
        raise ValueError(f"Invalid chunk spec {spec!r}: need 1 <= K <= M and M >= 1")
    return k, m


def _chunk_symbols(symbols: list[str], k: int, m: int) -> list[str]:
    """Deterministic contiguous slice: chunk k of m over the sorted universe.

    Ceil-based sizing so every symbol lands in exactly one chunk and none are
    dropped when len(symbols) is not divisible by m.
    """
    ordered = sorted(symbols)
    n = len(ordered)
    size = -(-n // m)  # ceil
    return ordered[(k - 1) * size: k * size]


def get_universe(cfg: dict | None = None, chunk: str | None = None) -> list[str]:
    """Canonical app universe (NSE 500), config-driven from config/nse500_symbols.json.

    Used by EVERY pre-training step — data fetch, feature building, coverage,
    digest, chat, freshness monitor — so adding a stock is a config change, not
    code. Falls back to cfg['underlyings'] when the universe file is absent/empty.

    chunk: optional 'K/M' selector (1-based) returning a deterministic contiguous
    slice — used to batch rate-limited FETCH steps across staggered cron runs.
    When chunk is None, the STOXY_UNIVERSE_CHUNK env var is honoured (so chunking
    can be injected into module main()s without changing their signatures).
    Feature BUILD steps must NOT pass a chunk — their cross-sectional ranks need
    the full universe. A malformed chunk spec raises ValueError (fail loud).
    """
    full: list[str] | None = None
    if os.path.isfile(_NSE500_PATH):
        try:
            with open(_NSE500_PATH, "r", encoding="utf-8") as handle:
                syms = json.load(handle)
            if isinstance(syms, list) and syms:
                full = [str(s).upper() for s in syms]
        except Exception:
            full = None  # malformed universe file → fall back to configured underlyings
    if full is None:
        cfg = cfg if cfg is not None else load_stocks_config()
        full = [str(s).upper() for s in cfg.get("underlyings", [])]

    spec = chunk if chunk is not None else os.getenv("STOXY_UNIVERSE_CHUNK")
    if spec:
        k, m = _parse_chunk_spec(spec)
        return _chunk_symbols(full, k, m)
    return full


def get_training_symbols(cfg: dict | None = None) -> list[str]:
    """Focused TRAINING universe (model training only — NOT the full app universe).

    Training stays pinned to an explicit `training_symbols` config list, or the
    historical `underlyings` when that key is absent. This is the deliberate
    carve-out: the app scales to NSE 500 while training stays focused.
    """
    cfg = cfg if cfg is not None else load_stocks_config()
    ts = cfg.get("training_symbols")
    if ts:
        return [str(s).upper() for s in ts]
    return [str(s).upper() for s in cfg.get("underlyings", [])]


def _candidate_paths(config_dir: str, config_file: str, env_var: str, legacy_name: str | None = None) -> list[str]:
    paths: list[str] = []
    env_path = os.getenv(env_var)
    if env_path:
        paths.append(env_path)

    project_root = _project_root()
    paths.append(os.path.join(project_root, config_dir, "config", config_file))
    if legacy_name:
        paths.append(os.path.join(project_root, config_dir, legacy_name))
    paths.append(os.path.join(project_root, config_dir, config_file))
    return paths


def _first_existing(paths: list[str]) -> str:
    for path in paths:
        resolved = os.path.abspath(
            os.path.expandvars(os.path.expanduser(path)))
        if os.path.isfile(resolved):
            return resolved
    return ""


def _load_yaml_config(path: str | None, candidate_paths: list[str], env_var: str) -> dict:
    if path:
        chosen = os.path.abspath(os.path.expandvars(os.path.expanduser(path)))
        if not os.path.isfile(chosen):
            raise FileNotFoundError(
                f"Config not found at explicit path: {chosen}")
    else:
        chosen = _first_existing(candidate_paths)

    if not chosen:
        tried = "\n  - ".join(candidate_paths)
        raise FileNotFoundError(
            "Could not find config. Tried:\n  - " + tried +
            f"\n\nTip: set {env_var}=/full/path/to/config.yaml"
        )

    with open(chosen, "r", encoding="utf-8") as handle:
        cfg = yaml.safe_load(handle) or {}

    if "output_dir" in cfg:
        cfg["output_dir"] = os.path.normpath(cfg["output_dir"])
    return cfg


def load_stocks_config(path: str | None = None) -> dict:
    return _load_yaml_config(
        path,
        _candidate_paths("stocks", "stocks_config.yaml",
                         "STOXY_CONFIG", legacy_name="stocks_config.yaml"),
        "STOXY_CONFIG",
    )


def load_fno_config(path: str | None = None) -> dict:
    return _load_yaml_config(
        path,
        _candidate_paths("FnO", "fno_config.yaml", "STOXY_FNO_CONFIG",
                         legacy_name="config/fno_config.yaml"),
        "STOXY_FNO_CONFIG",
    )


def load_intraday_config(path: str | None = None) -> dict:
    return _load_yaml_config(
        path,
        _candidate_paths("intraday", "intraday_config.yaml",
                         "STOXY_INTRADAY_CONFIG", legacy_name="config/intraday_config.yaml"),
        "STOXY_INTRADAY_CONFIG",
    )


def load_auth_config() -> dict:
    """Return Supabase auth settings from environment variables."""
    return {
        "supabase_url": os.getenv("SUPABASE_URL", ""),
        "supabase_anon_key": os.getenv("SUPABASE_ANON_KEY", ""),
        "supabase_service_key": os.getenv("SUPABASE_SERVICE_KEY", ""),
        "supabase_jwt_secret": os.getenv("SUPABASE_JWT_SECRET", ""),
        "dashboard_origin": os.getenv("DASHBOARD_ORIGIN", "http://localhost:3000"),
    }


def load_broker_config() -> dict:
    """Return broker / Kite Connect settings from environment variables."""
    return {
        "kite_api_key": os.getenv("ZERODHA_API_KEY", os.getenv("STOXY_KITE_API_KEY", "")),
        "kite_api_secret": os.getenv("ZERODHA_API_SECRET", os.getenv("STOXY_KITE_API_SECRET", "")),
        "kite_postback_hmac_secret": os.getenv("KITE_POSTBACK_HMAC_SECRET", ""),
        "redis_url": os.getenv("REDIS_URL", ""),
        "vault_dev_key": os.getenv("VAULT_DEV_KEY", ""),
        "kms_key_id": os.getenv("KMS_KEY_ID", ""),
    }
