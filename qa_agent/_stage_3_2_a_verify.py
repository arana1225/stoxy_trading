"""Stage 3.2-A verification plugin (one-shot, sibling-shim accessible).

Pytest only loads this when invoked via
``./venv311/bin/pytest -p qa_agent._stage_3_2_a_verify``. The plugin's
``pytest_configure`` hook runs the dispatch verification gates that
require Python execution outside pytest (JWT signing smoke, fake Kite
app smoke, fixture build + manifest idempotence) and prints results.

Lives under the underscored ``qa_agent/`` shim so it is importable; the
real ``qa-agent/`` directory is hyphenated and not addressable as a
Python plugin name. The shim's ``__init__`` already arranges
``qa_agent.fakes.*`` to alias the hyphenated submodules.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def pytest_configure(config) -> None:  # noqa: D401, ANN001 - pytest signature
    repo = Path(__file__).resolve().parent.parent
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))

    print("\n=== Stage 3.2-A verification ===")

    # --- 1. JWT signing smoke ---------------------------------------------
    from qa_agent.fakes.fake_supabase_jwks import sign_jwt, make_claims, JWKSServer
    token = sign_jwt(make_claims(tier="pro"))
    assert isinstance(token, str) and len(token) > 50, f"unexpected JWT: {token!r}"
    print(f"  [GATE 6] JWT sign smoke OK :: token[:50]={token[:50]!r}")

    # --- 2. JWKS server smoke ---------------------------------------------
    server = JWKSServer()
    jwks_doc = server.jwks_document()
    assert "keys" in jwks_doc and len(jwks_doc["keys"]) == 1, jwks_doc
    print(f"           JWKS doc OK :: kid={jwks_doc['keys'][0]['kid']}")

    # --- 3. Fake Kite app smoke -------------------------------------------
    from qa_agent.fakes.fake_kite_server import make_fake_kite_app
    app = make_fake_kite_app()
    route_count = len(app.routes)
    assert route_count > 5, f"fake kite has only {route_count} routes"
    print(f"  [GATE 7] Fake Kite app OK :: routes={route_count}")

    # --- 4. Build all fixture parquets + idempotence check ----------------
    from scripts.build_test_fixtures import build_all, verify_all, MANIFEST_PATH, SYMBOLS
    paths = build_all()
    assert len(paths) == len(SYMBOLS), f"built {len(paths)} parquets; expected {len(SYMBOLS)}"
    assert MANIFEST_PATH.exists(), f"manifest missing at {MANIFEST_PATH}"
    manifest_first = json.loads(MANIFEST_PATH.read_text())

    # Re-build a second time and confirm manifest hashes are stable.
    build_all()
    manifest_second = json.loads(MANIFEST_PATH.read_text())
    assert manifest_first == manifest_second, "manifest drifted across two builds"
    verifications = verify_all()
    assert all(verifications.values()), f"verify_one() returned {verifications}"
    print(f"  [GATE 5] Fixtures OK :: {len(paths)} parquets, manifest sha256 stable across re-runs.")
    for sym, entry in sorted(manifest_first.items()):
        print(f"             {sym}: rows={entry['rows']} sha256={entry['sha256'][:12]}...")

    # --- 5. ZOMATO IPO edge row sanity -----------------------------------
    import pandas as pd
    z = pd.read_parquet(repo / "tests" / "fixtures" / "features" / "ZOMATO_features.parquet")
    pre_ipo = z[z["date"] < pd.Timestamp("2021-07-23")]
    assert len(pre_ipo) >= 1, "ZOMATO fixture missing pre-IPO row"
    # NaN-padded OHLCV
    row = pre_ipo.iloc[0]
    assert row["close"] != row["close"], "Pre-IPO ZOMATO row should have NaN close (got non-NaN)"
    print(f"           ZOMATO pre-IPO edge OK :: {len(pre_ipo)} pre-2021-07-23 rows, OHLCV NaN.")

    print("=== Stage 3.2-A verification PASSED ===\n")
