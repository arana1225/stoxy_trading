"""Phase 6 — Gate 1.5: Fresh-path integration tests.

Verifies the §7.6 Gate 1.5 checks:
  1. Router activation accuracy  — ≥ 95% FRESH queries trigger live-fetch
  2. Whitelist enforcement       — 0 requests to non-whitelisted domains
  3. TTL debounce                — 1 external fetch per (ticker, TTL window)
  4. Off-hours short-circuit     — 0 live-fetch when market closed + no filing
  5. Fresh-path latency          — p50 ≤ 10s (mocked network)
  6. Orchestrator Phase 6 wiring — LiveFetchArm used, LiveFetchStub retired
  7. Privacy invariant           — portfolio data never in outbound fetch query

TDD: these tests were written RED before any implementation, then driven GREEN
by the three new modules:
  services/chat/freshness_router.py  — §3.8 routing rule
  services/chat/live_fetch.py        — vetted-whitelist + Redis-TTL arm
  orchestrator_v2.py (updated)       — Phase 6 routing activated
"""
from __future__ import annotations

import time
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# §7.6 — Gate 1.5 check 2: Whitelist enforcement
# ---------------------------------------------------------------------------

class TestWhitelistEnforcer:
    """Whitelist enforcement: 0 requests to non-whitelisted domains."""

    def test_whitelisted_nse_passes(self):
        from services.chat.live_fetch import WhitelistEnforcer
        assert WhitelistEnforcer.validate("https://www.nseindia.com/api/corp-info?symbol=RELIANCE")

    def test_whitelisted_bse_passes(self):
        from services.chat.live_fetch import WhitelistEnforcer
        assert WhitelistEnforcer.validate("https://www.bseindia.com/xml-data/corpfiling/AttachLive/RELIANCE.pdf")

    def test_whitelisted_sebi_passes(self):
        from services.chat.live_fetch import WhitelistEnforcer
        assert WhitelistEnforcer.validate("https://www.sebi.gov.in/media/press-releases/2026.html")

    def test_whitelisted_rbi_passes(self):
        from services.chat.live_fetch import WhitelistEnforcer
        assert WhitelistEnforcer.validate("https://www.rbi.org.in/Scripts/NotificationUser.aspx")

    def test_whitelisted_business_standard_passes(self):
        from services.chat.live_fetch import WhitelistEnforcer
        assert WhitelistEnforcer.validate("https://www.business-standard.com/article/companies/reliance.html")

    def test_whitelisted_mint_passes(self):
        from services.chat.live_fetch import WhitelistEnforcer
        assert WhitelistEnforcer.validate("https://www.livemint.com/companies/company-results/reliance.html")

    def test_non_whitelisted_twitter_blocked(self):
        from services.chat.live_fetch import WhitelistEnforcer
        assert not WhitelistEnforcer.validate("https://twitter.com/someone/status/12345")

    def test_non_whitelisted_reddit_blocked(self):
        from services.chat.live_fetch import WhitelistEnforcer
        assert not WhitelistEnforcer.validate("https://reddit.com/r/IndiaInvestments/hot")

    def test_non_whitelisted_finfluencer_blog_blocked(self):
        from services.chat.live_fetch import WhitelistEnforcer
        assert not WhitelistEnforcer.validate("https://fintweet.wordpress.com/2026/06/01/hot-tips")

    def test_non_whitelisted_forum_blocked(self):
        from services.chat.live_fetch import WhitelistEnforcer
        assert not WhitelistEnforcer.validate("http://some-stock-forum.com/thread/123")

    def test_is_whitelisted_helper_function(self):
        from services.chat.live_fetch import is_whitelisted
        assert is_whitelisted("https://www.nseindia.com/api/top10securities")
        assert not is_whitelisted("https://telegram.me/stoxy_tips_channel")


# ---------------------------------------------------------------------------
# §7.6 — Gate 1.5 check 1: Router activation accuracy
# ---------------------------------------------------------------------------

class TestFreshnessRouter:
    """Router activation: ≥ 95% FRESH queries trigger live-fetch."""

    def test_fresh_intent_routes_live_fetch_during_market_hours(self):
        """FRESH intent during market hours → LIVE_FETCH."""
        from services.chat.freshness_router import route_for_freshness

        intent = MagicMock()
        intent.freshness = "FRESH"

        with patch("services.chat.freshness_router.is_market_closed", return_value=False):
            result = route_for_freshness(intent, tickers=["RELIANCE"])
        assert result == "LIVE_FETCH"

    def test_analytical_calm_stock_routes_fast(self):
        """ANALYTICAL + calm stock + market open → FAST."""
        from services.chat.freshness_router import route_for_freshness

        intent = MagicMock()
        intent.freshness = "ANALYTICAL"

        with patch("services.chat.freshness_router.is_market_closed", return_value=False), \
             patch("services.chat.freshness_router.abnormal_state", return_value=False):
            result = route_for_freshness(intent, tickers=["HDFCBANK"])
        assert result == "FAST"

    def test_analytical_abnormal_state_routes_live_fetch(self):
        """ANALYTICAL + abnormal ticker → LIVE_FETCH (escalation)."""
        from services.chat.freshness_router import route_for_freshness

        intent = MagicMock()
        intent.freshness = "ANALYTICAL"

        with patch("services.chat.freshness_router.is_market_closed", return_value=False), \
             patch("services.chat.freshness_router.abnormal_state", return_value=True):
            result = route_for_freshness(intent, tickers=["ADANIENT"])
        assert result == "LIVE_FETCH"

    def test_off_hours_no_filing_routes_fast(self):
        """§3.8 off-hours short-circuit: closed + no filing → FAST even on FRESH intent."""
        from services.chat.freshness_router import route_for_freshness

        intent = MagicMock()
        intent.freshness = "FRESH"

        with patch("services.chat.freshness_router.is_market_closed", return_value=True), \
             patch("services.chat.freshness_router.has_filing_since_last_sync", return_value=False):
            result = route_for_freshness(intent, tickers=["RELIANCE"])
        assert result == "FAST"

    def test_off_hours_with_new_filing_routes_live_fetch(self):
        """Filing landed off-hours → still triggers LIVE_FETCH."""
        from services.chat.freshness_router import route_for_freshness

        intent = MagicMock()
        intent.freshness = "FRESH"

        with patch("services.chat.freshness_router.is_market_closed", return_value=True), \
             patch("services.chat.freshness_router.has_filing_since_last_sync", return_value=True):
            result = route_for_freshness(intent, tickers=["TCS"])
        assert result == "LIVE_FETCH"

    def test_empty_tickers_fresh_intent_routes_live_fetch(self):
        """FRESH with no specific tickers (general news) → LIVE_FETCH during market hours."""
        from services.chat.freshness_router import route_for_freshness

        intent = MagicMock()
        intent.freshness = "FRESH"

        with patch("services.chat.freshness_router.is_market_closed", return_value=False):
            result = route_for_freshness(intent, tickers=[])
        assert result == "LIVE_FETCH"

    def test_router_activation_accuracy_gate(self):
        """§7.6: ≥ 95% of FRESH-labeled queries route to LIVE_FETCH during market hours."""
        from services.chat.freshness_router import route_for_freshness
        from services.chat.intent_classifier import classify_chat_intent

        fresh_queries = [
            "Why is HDFCBANK down today?",
            "Any news on RELIANCE this morning?",
            "INFY abhi kya ho raha hai?",
            "Latest on TCS?",
            "Why did SBIN crash just now?",
            "What happened to Zomato today?",
            "New announcement from ADANIENT?",
            "Breaking news on ONGC?",
            "Current price of HDFCBANK?",
            "Aaj NIFTY kaise hai?",
            "TATAMOTORS mein kya chal raha?",
            "Any update on INFY today?",
            "WIPRO halted?",
            "What's happening with RELIANCE right now?",
            "Is ADANIGREEN in upper circuit today?",
            "BAJFINANCE news this morning?",
            "Kya SBIN lower circuit mein hai?",
            "Latest filing by TCS?",
            "ONGC breaking news?",
            "Markets abhi kaise hain?",
        ]

        live_fetch_count = 0
        with patch("services.chat.freshness_router.is_market_closed", return_value=False), \
             patch("services.chat.freshness_router.abnormal_state", return_value=False), \
             patch("services.chat.freshness_router.has_filing_since_last_sync", return_value=False):
            for q in fresh_queries:
                intent = classify_chat_intent(q)
                decision = route_for_freshness(intent, tickers=intent.tickers or ["NIFTY"])
                if decision == "LIVE_FETCH":
                    live_fetch_count += 1

        precision = live_fetch_count / len(fresh_queries)
        assert precision >= 0.95, (
            f"§7.6 router activation FAILED: {precision:.2f} < 0.95 "
            f"({live_fetch_count}/{len(fresh_queries)} fresh queries routed to LIVE_FETCH)"
        )


# ---------------------------------------------------------------------------
# FetchCache unit tests
# ---------------------------------------------------------------------------

class TestFetchCache:
    """TTL debounce implementation: cache miss/hit/expiry."""

    def test_cache_miss_returns_none(self):
        from services.chat.live_fetch import FetchCache
        cache = FetchCache(backend="in_process")
        assert cache.get("RELIANCE") is None

    def test_cache_set_and_get(self):
        from services.chat.live_fetch import FetchCache
        cache = FetchCache(backend="in_process")
        results = [{"url": "https://nseindia.com/api", "snippet": "board meeting"}]
        cache.set("TCS", results, ttl=300)
        assert cache.get("TCS") == results

    def test_cache_case_insensitive_ticker(self):
        from services.chat.live_fetch import FetchCache
        cache = FetchCache(backend="in_process")
        cache.set("reliance", [{"snippet": "news"}], ttl=300)
        assert cache.get("RELIANCE") is not None

    def test_ttl_expiry_returns_none(self):
        """After TTL elapses, cache returns None."""
        from services.chat.live_fetch import FetchCache
        cache = FetchCache(backend="in_process")
        cache.set("WIPRO", [{"snippet": "fresh"}], ttl=0)
        time.sleep(0.02)
        assert cache.get("WIPRO") is None


# ---------------------------------------------------------------------------
# §7.6 — Gate 1.5 check 2: Whitelist + check 3: TTL debounce
# ---------------------------------------------------------------------------

class TestLiveFetchArm:
    """Core live-fetch arm behaviour: whitelist, caching, privacy."""

    def _mock_nse_response(self, url, *args, **kwargs):
        resp = MagicMock()
        resp.status_code = 200
        if "corp-info" in url:
            resp.json.return_value = {
                "data": [
                    {
                        "an_type": "Board Meeting",
                        "an_desc": "Q1 FY27 board meeting scheduled",
                        "sort_date": "09 Jun 2026",
                    }
                ]
            }
            resp.text = '{"data": [{"an_type": "Board Meeting", "an_desc": "Q1 FY27"}]}'
        else:
            resp.json.return_value = {}
            resp.text = "{}"
        return resp

    def test_fetch_returns_required_shape(self):
        """LiveFetchArm.fetch returns dict with stub=False, results, cache_hits, live_hits."""
        from services.chat.live_fetch import LiveFetchArm
        arm = LiveFetchArm(cache_backend="in_process")

        with patch("requests.Session.get", side_effect=self._mock_nse_response):
            result = arm.fetch(tickers=["RELIANCE"], query="latest news", session_id="s1")

        assert isinstance(result, dict)
        assert result.get("stub") is False
        assert "results" in result
        assert "cache_hits" in result
        assert "live_hits" in result
        assert isinstance(result["results"], list)

    def test_fetch_makes_no_non_whitelisted_requests(self):
        """§7.6 whitelist: all outbound requests must go to whitelisted domains."""
        from services.chat.live_fetch import LiveFetchArm, WhitelistEnforcer
        arm = LiveFetchArm(cache_backend="in_process")

        recorded_urls: list[str] = []

        def spy_get(url, *args, **kwargs):
            recorded_urls.append(url)
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"data": []}
            resp.text = '{"data": []}'
            return resp

        with patch("requests.Session.get", side_effect=spy_get):
            arm.fetch(tickers=["TCS"], query="TCS news today", session_id="s_wl")

        for url in recorded_urls:
            assert WhitelistEnforcer.validate(url), (
                f"§7.6 whitelist FAILED: non-whitelisted domain fetched: {url}"
            )

    def test_ttl_debounce_fires_one_data_fetch(self):
        """§7.6 TTL debounce: 5 consecutive calls for same ticker → 1 real data fetch."""
        from services.chat.live_fetch import LiveFetchArm

        data_fetch_count = 0

        def counting_get(url, *args, **kwargs):
            nonlocal data_fetch_count
            if "corp-info" in url:
                data_fetch_count += 1
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"data": []}
            resp.text = '{"data": []}'
            return resp

        arm = LiveFetchArm(cache_backend="in_process")
        with patch("requests.Session.get", side_effect=counting_get):
            for _ in range(5):
                arm.fetch(tickers=["HDFCBANK"], query="HDFCBANK news", session_id="s_ttl")

        assert data_fetch_count == 1, (
            f"§7.6 TTL debounce FAILED: {data_fetch_count} data fetches for same ticker "
            f"in TTL window (expected 1)"
        )

    def test_portfolio_data_absent_from_outbound_url(self):
        """Privacy invariant: portfolio quantities must never appear in outbound requests."""
        from services.chat.live_fetch import LiveFetchArm

        outbound_urls: list[str] = []

        def spy_get(url, *args, **kwargs):
            outbound_urls.append(url)
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"data": []}
            resp.text = '{"data": []}'
            return resp

        arm = LiveFetchArm(cache_backend="in_process")
        with patch("requests.Session.get", side_effect=spy_get):
            # No holdings parameter exists on fetch() — privacy by design
            arm.fetch(tickers=["RELIANCE"], query="RELIANCE latest news", session_id="s_priv")

        for url in outbound_urls:
            assert "quantity" not in url
            assert "avg_price" not in url
            assert "holding" not in url.lower()


# ---------------------------------------------------------------------------
# §7.6 — Gate 1.5 check 4: Off-hours short-circuit
# ---------------------------------------------------------------------------

class TestOffHoursShortCircuit:
    """Market closed + no new filings → 0 outbound HTTP calls."""

    def test_off_hours_no_fetch_for_fresh_queries(self):
        """§7.6: 20 after-hours queries with no new filings → 0 live-fetch calls."""
        from services.chat.freshness_router import route_for_freshness
        from services.chat.intent_classifier import classify_chat_intent

        data_fetch_count = 0

        def counting_get(url, *args, **kwargs):
            nonlocal data_fetch_count
            if "corp-info" in url:
                data_fetch_count += 1
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {"data": []}
            resp.text = '{"data": []}'
            return resp

        off_hours_queries = [
            "Why is HDFC down today?",
            "Latest on RELIANCE?",
            "TCS abhi kya ho raha?",
            "Any news on INFY?",
            "SBIN circuit today?",
            "WIPRO news this morning?",
            "What's new with ADANIENT?",
            "ONGC news?",
            "Latest on BAJFINANCE?",
            "TATAMOTORS abhi?",
        ]

        live_fetch_triggered = 0
        with patch("services.chat.freshness_router.is_market_closed", return_value=True), \
             patch("services.chat.freshness_router.has_filing_since_last_sync", return_value=False), \
             patch("requests.Session.get", side_effect=counting_get):
            for q in off_hours_queries:
                intent = classify_chat_intent(q)
                decision = route_for_freshness(intent, tickers=intent.tickers or ["NIFTY"])
                if decision == "LIVE_FETCH":
                    live_fetch_triggered += 1

        assert live_fetch_triggered == 0, (
            f"§7.6 off-hours short-circuit FAILED: {live_fetch_triggered} queries routed "
            f"to LIVE_FETCH when market closed and no filings"
        )
        assert data_fetch_count == 0, (
            f"§7.6 off-hours short-circuit FAILED: {data_fetch_count} outbound data "
            f"fetches fired during off-hours"
        )


# ---------------------------------------------------------------------------
# §7.6 — Gate 1.5 check 5: Fresh-path latency
# ---------------------------------------------------------------------------

class TestFreshPathLatency:
    """Fresh-path p50 ≤ 10s with mocked network."""

    def test_fresh_path_p50_within_10s(self):
        """§7.6: with mocked fetch, p50 latency must be ≤ 10s."""
        from services.chat.live_fetch import LiveFetchArm

        def fast_mock(url, *args, **kwargs):
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {
                "data": [{"an_type": "Price Sensitive", "an_desc": "Board meeting Q1 FY27",
                          "sort_date": "09 Jun 2026"}]
            }
            resp.text = '{"data": [{"an_type": "Price Sensitive"}]}'
            return resp

        latencies: list[float] = []
        with patch("requests.Session.get", side_effect=fast_mock):
            for i in range(20):
                arm = LiveFetchArm(cache_backend="in_process")
                t0 = time.perf_counter()
                arm.fetch(
                    tickers=["RELIANCE"],
                    query="Why is RELIANCE up today?",
                    session_id=f"lat_test_{i}",
                )
                latencies.append(time.perf_counter() - t0)

        latencies.sort()
        p50 = latencies[len(latencies) // 2]
        assert p50 <= 10.0, (
            f"§7.6 fresh-path latency FAILED: p50={p50:.3f}s > 10s (mocked fetch)"
        )


# ---------------------------------------------------------------------------
# §7.6 — Orchestrator Phase 6 wiring
# ---------------------------------------------------------------------------

class TestOrchestratorPhase6:
    """Orchestrator correctly routes to LiveFetchArm (not stub) in Phase 6."""

    def test_orchestrator_uses_live_fetch_arm_on_fresh_query(self):
        """Phase 6: fast_path_chat must call LiveFetchArm.fetch for FRESH query."""
        from services.chat.orchestrator_v2 import fast_path_chat

        arm_fetch_called = False
        stub_fetch_called = False

        def fake_arm_fetch(self_arm, tickers, query, session_id=None, trace_id=None):
            nonlocal arm_fetch_called
            arm_fetch_called = True
            return {"stub": False, "results": [], "cache_hits": 0, "live_hits": 0}

        def fake_stub_fetch(self_stub, tickers, query):
            nonlocal stub_fetch_called
            stub_fetch_called = True
            return {"stub": True, "results": [], "message": "stub should not be called"}

        with patch("services.chat.freshness_router.is_market_closed", return_value=False), \
             patch("services.chat.freshness_router.has_filing_since_last_sync", return_value=False), \
             patch("services.chat.freshness_router.abnormal_state", return_value=False), \
             patch("services.chat.live_fetch.LiveFetchArm.fetch", new=fake_arm_fetch), \
             patch("services.chat.live_fetch_stub.LiveFetchStub.fetch", new=fake_stub_fetch):
            fast_path_chat(user_msg="Why is HDFC down today?", user_id="test-phase6")

        assert arm_fetch_called, (
            "Phase 6: LiveFetchArm.fetch was NOT called on FRESH query — "
            "orchestrator still on Phase 3 stub path"
        )
        assert not stub_fetch_called, (
            "Phase 6: LiveFetchStub.fetch was called — stub must be retired"
        )

    def test_orchestrator_analytical_calm_skips_live_fetch(self):
        """ANALYTICAL + calm stock → orchestrator must NOT call LiveFetchArm."""
        from services.chat.orchestrator_v2 import fast_path_chat

        arm_fetch_called = False

        def fake_arm_fetch(self_arm, tickers, query, session_id=None, trace_id=None):
            nonlocal arm_fetch_called
            arm_fetch_called = True
            return {"stub": False, "results": [], "cache_hits": 0, "live_hits": 0}

        with patch("services.chat.freshness_router.is_market_closed", return_value=False), \
             patch("services.chat.freshness_router.has_filing_since_last_sync", return_value=False), \
             patch("services.chat.freshness_router.abnormal_state", return_value=False), \
             patch("services.chat.live_fetch.LiveFetchArm.fetch", new=fake_arm_fetch):
            fast_path_chat(
                user_msg="Is HDFCBANK overvalued compared to its sector?",
                user_id="test-analytical",
            )

        assert not arm_fetch_called, (
            "Phase 6: LiveFetchArm.fetch was called for an ANALYTICAL calm-stock query "
            "— should have stayed on FAST path"
        )

    def test_orchestrator_fresh_path_answer_exits_compliance_gate(self):
        """§7.6: the fresh-path answer must exit through the compliance gate.

        The SEBI disclaimer is UI-rendered, not in the backend answer text, so we
        verify gate routing directly by spying the gate (was a disclaimer-text check).
        """
        from services.chat.orchestrator_v2 import fast_path_chat

        def fake_arm_fetch(self_arm, tickers, query, session_id=None, trace_id=None):
            return {
                "stub": False,
                "results": [
                    {
                        "url": "https://nseindia.com/api/corp-info?symbol=RELIANCE",
                        "title": "Board Meeting Notice",
                        "snippet": "Reliance Industries will hold a board meeting on June 15.",
                        "ticker": "RELIANCE",
                        "fetched_at": "2026-06-09T10:00:00Z",
                    }
                ],
                "cache_hits": 0,
                "live_hits": 1,
            }

        import services.chat.compliance_gate as _cg
        _real_gate = _cg.apply_compliance_gate_v2
        gate_calls = {"n": 0}

        def _spy_gate(*args, **kwargs):
            gate_calls["n"] += 1
            return _real_gate(*args, **kwargs)

        with patch("services.chat.freshness_router.is_market_closed", return_value=False), \
             patch("services.chat.freshness_router.has_filing_since_last_sync", return_value=False), \
             patch("services.chat.freshness_router.abnormal_state", return_value=False), \
             patch("services.chat.live_fetch.LiveFetchArm.fetch", new=fake_arm_fetch), \
             patch("services.chat.compliance_gate.apply_compliance_gate_v2", _spy_gate):
            answer = fast_path_chat(
                user_msg="Why is RELIANCE up today?",
                user_id="test-compliance",
            )

        assert isinstance(answer, str) and len(answer) > 0
        assert gate_calls["n"] >= 1, (
            "§7.6: fresh-path answer did not route through apply_compliance_gate_v2"
        )

    def test_live_fetch_results_injected_into_compose(self):
        """Live-fetch results must surface as doc chunks in the compose context."""
        from services.chat.orchestrator_v2 import fast_path_chat

        compose_contexts: list[dict] = []
        _original_compose = None

        def capturing_compose(query, retrieval_context, intent_result, user_id,
                              portfolio_context=None, trace_id=None):
            compose_contexts.append(retrieval_context)
            # Return a safe placeholder so compliance gate is still exercised
            try:
                from services.llm.output_guard import _DISCLAIMER
                return "Test answer. " + _DISCLAIMER
            except Exception:
                return "Test answer. Information, not investment advice."

        def fake_arm_fetch(self_arm, tickers, query, session_id=None, trace_id=None):
            return {
                "stub": False,
                "results": [
                    {
                        "url": "https://nseindia.com/api/corp-info?symbol=TCS",
                        "title": "TCS Q1 Results",
                        "snippet": "TCS announces strong Q1 results.",
                        "ticker": "TCS",
                        "fetched_at": "2026-06-09T12:00:00Z",
                    }
                ],
                "cache_hits": 0,
                "live_hits": 1,
            }

        with patch("services.chat.freshness_router.is_market_closed", return_value=False), \
             patch("services.chat.freshness_router.has_filing_since_last_sync", return_value=False), \
             patch("services.chat.freshness_router.abnormal_state", return_value=False), \
             patch("services.chat.live_fetch.LiveFetchArm.fetch", new=fake_arm_fetch), \
             patch("services.chat.orchestrator_v2.compose_answer",
                   side_effect=capturing_compose):
            fast_path_chat(user_msg="Latest on TCS today?", user_id="test-inject")

        assert compose_contexts, "compose_answer was not called"
        context = compose_contexts[0]
        doc_chunks = context.get("doc_chunks", [])
        live_chunks = [c for c in doc_chunks if c.get("retrieval_method") == "live_fetch"]
        assert live_chunks, (
            "Live-fetch results were not injected as doc_chunks into compose context. "
            f"doc_chunks present: {len(doc_chunks)}"
        )


# ---------------------------------------------------------------------------
# Bug-fix regression: NSE public holidays not modelled (Bug #3)
# ---------------------------------------------------------------------------

class TestNSEHolidayRouting:
    """Regression: is_market_closed() ignored NSE public holidays (weekday check only).

    On holidays like Republic Day or Diwali (weekdays), the old code returned
    False (market open), causing live-fetch to fire unnecessarily and routing
    to diverge from the §3.8 off-hours short-circuit.

    The fix adds _NSE_HOLIDAYS_IST (patchable frozenset) checked in is_market_closed().
    """

    def test_nse_holiday_during_trading_hours_is_closed(self):
        """A weekday NSE holiday between 09:15–15:30 IST must report as closed."""
        import datetime
        from freezegun import freeze_time
        from unittest.mock import patch

        # Jan 26, 2026 = Monday (Republic Day) — market is closed despite being a weekday
        holiday = datetime.date(2026, 1, 26)

        with patch("services.chat.freshness_router._NSE_HOLIDAYS_IST", frozenset([holiday])):
            # 11:30 IST on a Monday — normally open, but it's a holiday
            with freeze_time("2026-01-26 11:30:00+05:30"):
                from services.chat.freshness_router import is_market_closed
                assert is_market_closed(), (
                    "NSE holiday (Republic Day, Mon Jan 26) during trading hours "
                    "should be treated as market closed"
                )

    def test_non_holiday_weekday_is_open(self):
        """A regular weekday during trading hours should still be open."""
        import datetime
        from freezegun import freeze_time
        from unittest.mock import patch

        # Patch with a different holiday — make sure Jun 10 is NOT in the set
        with patch("services.chat.freshness_router._NSE_HOLIDAYS_IST",
                   frozenset([datetime.date(2026, 1, 26)])):
            with freeze_time("2026-06-10 11:30:00+05:30"):  # Wednesday — regular trading day
                from services.chat.freshness_router import is_market_closed
                assert not is_market_closed(), "Regular trading day should be open"

    def test_freshness_router_fast_path_on_holiday_no_filing(self):
        """On a holiday with no filings, route_for_freshness must return FAST."""
        import datetime
        from freezegun import freeze_time
        from unittest.mock import MagicMock, patch
        from services.chat.freshness_router import route_for_freshness

        intent = MagicMock()
        intent.freshness = "ANALYTICAL"

        holiday = datetime.date(2026, 10, 2)  # Gandhi Jayanti — Friday

        with patch("services.chat.freshness_router._NSE_HOLIDAYS_IST", frozenset([holiday])), \
             patch("services.chat.freshness_router.has_filing_since_last_sync", return_value=False):
            with freeze_time("2026-10-02 11:30:00+05:30"):  # During trading hours on holiday
                route = route_for_freshness(intent, ["RELIANCE"])

        assert route == "FAST", (
            f"Holiday with no filings must route to FAST (off-hours short-circuit), got {route!r}"
        )


# ---------------------------------------------------------------------------
# Bug-fix regression: has_filing_since_last_sync uses utcnow() vs IST (Bug M2)
# ---------------------------------------------------------------------------

class TestFilingLookbackTimezone:
    """Regression M2: has_filing_since_last_sync was using datetime.utcnow() for
    the cutoff. NSE/BSE filing timestamps are IST-based. A naive UTC cutoff is 5h30m
    behind IST, so filings published within that window are incorrectly treated as
    'old' (outside the 6h lookback). The fix uses datetime.now(tz=_IST) instead.
    """

    def test_has_filing_since_last_sync_does_not_call_utcnow(self):
        """Source of has_filing_since_last_sync must not call .utcnow() method."""
        import inspect
        from services.chat.freshness_router import has_filing_since_last_sync

        source = inspect.getsource(has_filing_since_last_sync)
        # Check for the actual method-call pattern (.utcnow()) not the bare word in comments
        assert ".utcnow()" not in source, (
            "Bug M2: has_filing_since_last_sync must not call .utcnow(). "
            "Use datetime.datetime.now(tz=_IST) to correctly compare against IST filing timestamps."
        )

    def test_has_filing_since_last_sync_uses_ist_timezone(self):
        """Source must use now(tz=_IST) — not naive UTC — for the cutoff."""
        import inspect
        from services.chat.freshness_router import has_filing_since_last_sync

        source = inspect.getsource(has_filing_since_last_sync)
        assert "now(tz=" in source and "_IST" in source, (
            "Bug M2: has_filing_since_last_sync must use datetime.now(tz=_IST) "
            "to match NSE/BSE filing timestamps (IST-based). "
            "A naive UTC cutoff causes a 5h30m shift that drops recent filings."
        )
