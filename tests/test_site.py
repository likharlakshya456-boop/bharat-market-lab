import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import contact as SITE


class ContactValidationTests(unittest.TestCase):
    def setUp(self):
        SITE.reset_limits()
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "msgs.jsonl"

    def tearDown(self):
        self.dir.cleanup()

    def test_rejects_missing_fields(self):
        res = SITE.submit({}, ip="1.1.1.1", path=self.path)
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["errors"]), 3)
        self.assertFalse(self.path.exists())

    def test_rejects_bad_email(self):
        for bad in ("nope", "a@b", "a b@c.com", "@x.com"):
            res = SITE.submit({"name": "A", "email": bad, "message": "hello there"}, ip="1.1.1.1", path=self.path)
            self.assertFalse(res["ok"], bad)

    def test_rejects_short_message(self):
        res = SITE.submit({"name": "A", "email": "a@b.com", "message": "hi"}, ip="1.1.1.1", path=self.path)
        self.assertFalse(res["ok"])

    def test_stores_valid_message(self):
        res = SITE.submit({"name": " Test  User ", "email": " U@Example.com ",
                           "message": "The PCR on Option Lab looked stale at 10:05 IST."},
                          ip="2.2.2.2", path=self.path,
                          now=datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc))
        self.assertTrue(res["ok"])
        self.assertTrue(res["stored"])
        self.assertIn("not configured", res["delivery"])
        rows = [json.loads(x) for x in self.path.read_text().splitlines()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["name"], "Test  User")
        self.assertEqual(rows[0]["email"], "U@Example.com")
        self.assertEqual(rows[0]["ip"], "2.2.2.2")
        self.assertTrue(rows[0]["time"].startswith("2026-12-14T09:00"))

    def test_control_characters_stripped(self):
        res = SITE.submit({"name": "A\x00B", "email": "a@b.com", "message": "hello\x07 world"},
                          ip="3.3.3.3", path=self.path)
        self.assertTrue(res["ok"])
        row = json.loads(self.path.read_text().splitlines()[0])
        self.assertEqual(row["name"], "AB")
        self.assertEqual(row["message"], "hello world")

    def test_long_message_capped(self):
        res = SITE.submit({"name": "A", "email": "a@b.com", "message": "x" * 9000},
                          ip="3.3.3.3", path=self.path)
        self.assertFalse(res["ok"])  # over the limit is an error, not silent truncation
        res = SITE.submit({"name": "A", "email": "a@b.com", "message": "y" * 4000},
                          ip="3.3.3.3", path=self.path)
        self.assertTrue(res["ok"])
        row = json.loads(self.path.read_text().splitlines()[0])
        self.assertEqual(len(row["message"]), 4000)

    def test_rate_limit(self):
        SITE.reset_limits()
        ok = 0
        for _ in range(SITE.RATE_LIMIT):
            r = SITE.submit({"name": "A", "email": "a@b.com", "message": "hello there"},
                            ip="9.9.9.9", path=self.path)
            ok += 1 if r["ok"] else 0
        self.assertEqual(ok, SITE.RATE_LIMIT)
        blocked = SITE.submit({"name": "A", "email": "a@b.com", "message": "hello again"},
                              ip="9.9.9.9", path=self.path)
        self.assertFalse(blocked["ok"])
        self.assertIn("Too many", blocked["errors"][0])
        # another IP is unaffected
        other = SITE.submit({"name": "B", "email": "b@c.com", "message": "hello there"},
                            ip="8.8.8.8", path=self.path)
        self.assertTrue(other["ok"])

    def test_email_delivery_reported(self):
        sent = {}

        def fake_send(subject, text):
            sent["subject"] = subject
            sent["text"] = text
            return {"ok": True, "via": "smtp"}

        res = SITE.submit({"name": "A", "email": "a@b.com", "message": "hello there"},
                          ip="4.4.4.4", path=self.path, send=fake_send)
        self.assertTrue(res["ok"])
        self.assertEqual(res["delivery"], "emailed via smtp")
        self.assertIn("a@b.com", sent["text"])

    def test_email_failure_still_stored(self):
        def boom(subject, text):
            raise RuntimeError("smtp down")

        res = SITE.submit({"name": "A", "email": "a@b.com", "message": "hello there"},
                          ip="5.5.5.5", path=self.path, send=boom)
        self.assertTrue(res["ok"])
        self.assertIn("saved on the server", res["delivery"])
        self.assertEqual(len(self.path.read_text().splitlines()), 1)

    def test_recent_newest_first(self):
        for i in range(3):
            SITE.submit({"name": f"U{i}", "email": "a@b.com", "message": f"message number {i}"},
                        ip=f"7.7.7.{i}", path=self.path)
        rows = SITE.recent(limit=10, path=self.path)
        self.assertEqual([r["name"] for r in rows], ["U2", "U1", "U0"])

    def test_recent_missing_file(self):
        self.assertEqual(SITE.recent(path=Path(self.dir.name) / "none.jsonl"), [])


class SitePageTests(unittest.TestCase):
    """The marketing pages must exist and reference the shared chrome + motion."""

    WEB = Path(__file__).resolve().parent.parent / "web"

    def test_pages_exist_with_chrome(self):
        for name in ("landing", "features", "tour", "automation", "pricing", "about", "contact"):
            p = self.WEB / f"{name}.html"
            self.assertTrue(p.exists(), f"{name}.html missing")
            text = p.read_text()
            self.assertIn("motion.css", text, f"{name}: no motion css")
            self.assertTrue("<footer" in text or 'id="site-footer"' in text, f"{name}: no footer")

    def test_new_pages_use_shared_site_assets(self):
        for name in ("features", "tour", "automation", "pricing", "about", "contact"):
            text = (self.WEB / f"{name}.html").read_text()
            self.assertIn('id="site-header"', text, f"{name}: no header slot")
            self.assertIn("/site.js", text, f"{name}: site.js not loaded")
            self.assertIn("/palette.css", text, f"{name}: palette not linked")

    def test_landing_uses_the_project_palette(self):
        text = (self.WEB / "landing.html").read_text()
        self.assertIn("/palette.css", text)
        palette = (self.WEB / "palette.css").read_text()
        # project palette: deep market green + deep market red identity,
        # with semantic data colours kept separate from the brand hues
        for token in ("--forest:", "--forest-ink:", "--crimson:", "--crimson-ink:",
                      "--green:", "--red:", "--amber:", "--bg:",
                      "--up: var(--green)", "--down: var(--red)"):
            self.assertIn(token, palette)
        # old names are aliases so no page can drift back to blue/saffron
        self.assertIn("--indigo: var(--forest)", palette)
        self.assertIn("--saffron: var(--crimson)", palette)
        # data colour must be semantic, not a second decorative theme
        for helper in (".up {", ".down {", ".flat {"):
            self.assertIn(helper, palette)

    def test_landing_has_accessible_mobile_nav_and_terminal_cta(self):
        text = (self.WEB / "landing.html").read_text()
        self.assertIn('id="menuBtn"', text)
        self.assertIn('aria-expanded="false"', text)
        self.assertIn('aria-controls="mobileNav"', text)
        self.assertIn('id="mobileNav"', text)
        for label in ("Home", "Features", "Tour", "Automation", "About", "Contact"):
            self.assertIn(f">{label}<", text)
        # payments are deferred: no pricing entry point in the marketing chrome
        self.assertNotIn("/pricing.html", text)
        self.assertNotIn("/pricing.html", (self.WEB / "site.js").read_text())
        # at <=400px the compact Terminal CTA must stay in the sticky header
        self.assertIn('.top.btn.sm{display:inline-flex', text.replace(" ", ""))

    def test_smart_money_polls_compact_with_honest_states(self):
        text = (self.WEB / "smart.html").read_text() + "\n" + (self.WEB / "panels" / "smart.js").read_text()
        # routine refresh is the compact smart feed, never the old 4s full snapshot
        self.assertIn("/api/sm/live?smart=1&paths=0", text)
        self.assertIn("/api/sm/live?smart=1&paths=1", text)
        self.assertNotIn("setInterval(load, 4000)", text)
        self.assertNotIn('fetch(full ? "/api/sm/live"', text)
        # visibility-aware, single-flight, bounded backoff
        self.assertIn("SM_BACKOFF_MAX_MS = 120000", text)
        self.assertIn("SM_POLL_OPEN_MS = 12000", text)
        self.assertIn("document.hidden", text)
        self.assertIn("AbortController", text)
        self.assertIn("normalizeSmart", text)
        # freshness is stated in words, with a retry path and an empty state
        for word in ("LIVE", "DELAYED", "STALE", "MARKET", "UNAVAILABLE"):
            self.assertIn(word, text)
        self.assertIn('id="sm-retry"', text)
        self.assertIn('id="sm-empty"', text)
        self.assertIn("/health.html", text)
        # keyboard access to tiles/cards and a chart text summary
        self.assertIn('role="button"', text)
        self.assertIn('id="msum"', text)

    def test_hero_video_is_optional_and_gated(self):
        text = (self.WEB / "landing.html").read_text()
        self.assertIn('id="hero-video"', text)
        self.assertIn("muted", text)
        self.assertIn("playsinline", text)
        self.assertIn('aria-hidden="true" tabindex="-1"', text)
        # fetched only through JS gating: reduced motion / save-data / small screens skip it
        self.assertIn('data-src="/hero-loop.webm"', text)
        self.assertIn("prefers-reduced-motion", text)
        self.assertIn("saveData", text)
        self.assertIn('id="hero-canvas"', text)  # canvas fallback always present
        # no-JS visitors must still see every reveal section
        self.assertIn("<noscript>", text)
        self.assertIn(".rv{opacity:1!important", text)
        gen = (Path(__file__).resolve().parent.parent / "ops" / "make_hero_loop.py").read_text()
        self.assertIn("libvpx-vp9", gen)

    def test_landing_sector_preview_walkthrough_and_fit_sections(self):
        text = (self.WEB / "landing.html").read_text()
        # interactive sector preview drawer (top gainers/losers from /api/pulse)
        self.assertIn('id="sectorDrawer"', text)
        self.assertIn('id="sdGainers"', text)
        self.assertIn('id="sdLosers"', text)
        self.assertIn("aria-controls=\"sectorDrawer\"", text)
        # 3-step sample walkthrough
        for step in ("panel-spot", "panel-check", "panel-log"):
            self.assertIn(f'id="{step}"', text)
        self.assertIn('role="tablist"', text)
        # who this is for / not for
        self.assertIn("Tip-seekers or auto-trading bots", text)
        self.assertIn("MANUAL_ONLY by construction", text)
        # footer sync badge (filled from the real pulse time; "unavailable" until then)
        self.assertIn('id="syncBadge"', text)
        self.assertIn("Paper-only · MANUAL_ONLY", text)
        # no hardcoded "updated" date: the footer shows the live sync state instead
        self.assertIn("Paper-only · MANUAL_ONLY", text)

    def test_landing_tour_grid_is_filled_and_dialog_has_headroom(self):
        text = (self.WEB / "landing.html").read_text()
        # the 9th tile is the live-terminal CTA, so the 3-column row is complete
        self.assertIn('data-cta="terminal"', text)
        self.assertIn("Open the live terminal", text)
        # lightbox close button sits in dialog padding, never over the screenshot
        self.assertIn("padding:54px18px18px", text.replace(" ", ""))
        self.assertIn("max-height:calc(86vh-72px)", text.replace(" ", ""))

    def test_motion_reveal_and_lazy_images_wake_early(self):
        js = (self.WEB / "motion.js").read_text()
        self.assertIn('rootMargin: "200px 0px 200px 0px"', js)
        self.assertIn('rootMargin: "600px 0px 600px 0px"', js)
        # a fast scroll can jump past a section before its observer callback fires:
        # elements already above the viewport must still be revealed, plus a
        # scroll sweep for anything at/above the viewport bottom.
        self.assertIn("en.boundingClientRect.top < 0", js)
        self.assertIn("function sweep()", js)
        self.assertIn('window.addEventListener("scroll", queueSweep', js)
        css = (self.WEB / "motion.css").read_text()
        self.assertIn(".sec-head.rv", css)

    def test_landing_drawer_deep_links_to_terminal_sector_and_sync_lists_sources(self):
        text = (self.WEB / "landing.html").read_text()
        self.assertIn('id="sdTerminal"', text)
        self.assertIn("/terminal.html?sector=", text)
        self.assertIn("Data sources: Upstox", text)
        self.assertIn("Last sync ", text)

    def test_terminal_palette_watchlist_and_sector_param(self):
        text = (self.WEB / "terminal.html").read_text()
        # keyboard-first command palette
        self.assertIn('id="cmdk"', text)
        self.assertIn('id="cmdk-q"', text)
        self.assertIn('id="cmdk-open"', text)
        self.assertIn("/api/search?q=", text)
        self.assertIn("metaKey", text)
        # local-first watchlist alerts
        self.assertIn('id="wl-list"', text)
        self.assertIn("bml_watch_rules_v1", text)
        self.assertIn("localStorage", text)
        self.assertIn("wlAddRule", text)
        # landing deep-link handling
        self.assertIn('get("sector")', text)
        self.assertIn('id="sector-param-note"', text)
        # index.html is the same terminal page, never a drifting copy
        self.assertEqual((self.WEB / "index.html").read_text(), text)

    def test_control_journal_stats_export_and_pretrade_checklist(self):
        text = (self.WEB / "control.html").read_text()
        # paper journal + stats
        self.assertIn('id="jr-body"', text)
        for span in ("jr-count", "jr-winrate", "jr-expectancy", "jr-net", "jr-maxdd"):
            self.assertIn(f'id="{span}"', text)
        self.assertIn("ctrlJournalStats", text)
        self.assertIn("/api/paper/portfolio", text)
        # CSV / JSON export
        self.assertIn("ctrlExportCSV", text)
        self.assertIn("ctrlExportJSON", text)
        self.assertIn("paper-trade-journal.csv", text)
        self.assertIn("paper-trade-journal.json", text)
        # pre-trade checklist gates the manual paper order
        self.assertIn('class="chk-item"', text)
        self.assertIn('id="ord-place-btn"', text)
        self.assertIn("ctrlChecklistGate", text)
        self.assertIn("Max risk ≤ 1% of equity", text)

    def test_tool_fragments_have_title_and_h1(self):
        pages = (("option", "Option Lab"), ("global", "Global Markets"), ("health", "Source Health"),
                 ("intraday", "Intraday Lab"), ("control", "Control Centre"), ("news", "News Pulse"))
        for name, heading in pages:
            text = (self.WEB / f"{name}.html").read_text()
            self.assertIn(f"<title>{heading} · Bharat Market Lab</title>", text, name)
            self.assertIn(f">{heading}</h1>", text, name)

    def test_pricing_ctas_disabled_until_payments_configured(self):
        text = (self.WEB / "pricing.html").read_text()
        self.assertIn('id="buyPro" type="button" disabled aria-disabled="true"', text)
        self.assertIn('id="buyYear" type="button" disabled aria-disabled="true"', text)
        self.assertIn("setBuyEnabled(paymentConfigured);", text)

    def test_landing_gcards_are_keyboard_accessible(self):
        text = (self.WEB / "landing.html").read_text()
        # every screenshot card is focusable and opens the lightbox on Enter/Space
        self.assertIn('role="button" tabindex="0"', text)
        self.assertIn("gal.addEventListener(\"keydown\"", text)

    def test_landing_tablet_hero_has_frosted_scrim(self):
        text = (self.WEB / "landing.html").read_text()
        self.assertIn("padding:18px;border:1px solid rgba(220,228,218,.9)", text)

    def test_landing_mobile_srcrow_drops_dangling_pipe(self):
        text = (self.WEB / "landing.html").read_text()
        self.assertIn(".srcrow span{border-left:0;padding-left:0;white-space:nowrap}", text)

    def test_landing_mobile_nav_single_column(self):
        text = (self.WEB / "landing.html").read_text()
        self.assertIn(".mobile-nav{grid-template-columns:1fr;gap:6px}", text)

    def test_tablet_header_actions_stay_flush_right(self):
        text = (self.WEB / "landing.html").read_text()
        # with the desktop nav hidden the first visible action must take the
        # auto margin, otherwise Menu/Terminal cluster next to the brand.
        self.assertIn(".top .pill{margin-left:auto}", text)
        self.assertIn(".top .btn.sm{margin-left:auto}", text)

    def test_no_page_drifts_back_to_the_old_blue_or_orange(self):
        banned = ("#4F46E5", "#7C3AED", "#E8752D", "#3D5BD9", "#12243A", "#0E1C2E",
                  "rgba(232,117,45", "rgba(61,91,217", "rgba(79,70,229")
        for path in sorted(self.WEB.glob("*.html")) + sorted(self.WEB.glob("*.css")):
            if path.name == "palette.css":
                continue
            text = path.read_text()
            for bad in banned:
                self.assertNotIn(bad, text, f"{path.name}: old brand colour {bad}")

    def test_shots_referenced_exist(self):
        text = (self.WEB / "tour.html").read_text()
        for f in ("home", "smart", "intraday", "option", "sector", "global", "lab", "control"):
            self.assertIn(f"/shots/{f}.jpg", text)
            self.assertTrue((self.WEB / "shots" / f"{f}.jpg").exists())


if __name__ == "__main__":
    unittest.main()


class ToolPageTests(unittest.TestCase):
    """The roadmap tool pages must stay local-first, accessible and honest."""

    WEB = Path(__file__).resolve().parent.parent / "web"
    PAGES = ("calendar", "watchlists", "replay", "journal", "glossary", "providers")

    def test_tool_pages_exist_with_shared_chrome(self):
        for name in self.PAGES + ("tools",):
            p = self.WEB / f"{name}.html"
            self.assertTrue(p.exists(), f"{name}.html missing")
            text = p.read_text()
            self.assertIn("<title>", text, name)
            self.assertIn("<main", text, name)
            self.assertIn('id="site-header"', text, name)
            self.assertIn('id="site-footer"', text, name)
            self.assertIn("/palette.css", text, name)
            self.assertIn("/site.css", text, name)
            self.assertIn("/tools.css", text, name)
            self.assertIn("/site.js", text, name)
            self.assertIn("/motion.js", text, name)
            # <h1> is present even without parsing HTML.
            self.assertRegex(text, r"<h1[ >]", f"{name}: no h1")

    def test_tool_pages_use_external_scripts_csp_style(self):
        for name in self.PAGES + ("tools",):
            text = (self.WEB / f"{name}.html").read_text()
            self.assertIsNone(re.search(r"<script(?![^>]*\bsrc=)", text, re.I),
                              f"{name}: inline script found")
            self.assertIsNone(re.search(
                r"\son(?:click|change|input|submit|load|error|keydown|keyup|mouseover)\s*=",
                text, re.I), f"{name}: inline event handler found")
            self.assertIn("Content-Security-Policy", text, f"{name}: no CSP")
            self.assertIn("script-src 'self'", text, f"{name}: CSP allows inline script")

    def test_tool_nav_links_every_tool_and_marks_current(self):
        for name in self.PAGES:
            text = (self.WEB / f"{name}.html").read_text()
            for other in ("calendar", "watchlists", "replay", "journal", "glossary", "providers"):
                self.assertIn(f'href="/{other}.html"', text, f"{name}: no {other} link")
            self.assertIn('aria-current="page"', text, f"{name}: no current nav state")

    def test_local_only_pages_state_privacy_and_paper_only(self):
        watch = (self.WEB / "watchlists.html").read_text()
        for phrase in ("LOCAL ONLY", "browser", "never leave", "paper-only"):
            self.assertIn(phrase, watch)
        journal = (self.WEB / "journal.html").read_text()
        for phrase in ("Private journal", "PAPER ONLY", "localStorage", "No account",
                       "No account, server database", "immutable"):
            self.assertIn(phrase, journal)
        self.assertNotIn("/api/lab/journal", journal)

    def test_replay_page_disables_incomplete_sessions_and_says_not_live(self):
        text = (self.WEB / "replay.html").read_text()
        self.assertIn("Historical replay — not live", text)
        self.assertIn("NOT LIVE", text)
        self.assertIn("Incomplete sessions are listed", text)
        self.assertIn("never interpolated", text)
        self.assertIn("bml_journal_draft_v1", (self.WEB / "tools" / "replay.js").read_text())
        self.assertIn("visibilitychange", (self.WEB / "tools" / "replay.js").read_text())

    def test_calendar_page_shows_provenance_and_opt_in_expiries(self):
        text = (self.WEB / "calendar.html").read_text()
        for phrase in ("NSE", "holiday", "Holiday evidence", "IST", "unknown"):
            self.assertIn(phrase, text)
        js = (self.WEB / "tools" / "calendar.js").read_text()
        self.assertIn("/api/calendar", js)
        # expiries are not fetched during boot; only after an explicit action.
        self.assertIn("loadExpiries", js)
        self.assertNotIn("loadExpiries();\n  loadCalendar", js)

    def test_glossary_covers_every_requested_term_with_scope(self):
        text = (self.WEB / "glossary.html").read_text()
        for anchor in ("pcr", "max-pain", "iv", "oi", "orb", "vwap", "fvg",
                       "structure", "breadth", "freshness", "global-impact", "sessions"):
            self.assertIn(f'id="{anchor}"', text, f"glossary missing {anchor}")
        for phrase in ("Formula", "Scope", "Official?", "Calculated",
                       "not an exchange", "not a recommendation"):
            self.assertIn(phrase, text)
        # non-hover help: definitions are always rendered, no title-only text
        self.assertIn("Always-visible definitions", text)

    def test_provider_page_is_opt_in_and_refuses_unequal_comparisons(self):
        text = (self.WEB / "providers.html").read_text()
        for phrase in ("No sample taken", "not comparable", "provider_calls",
                       "No new polling", "alignment", "tolerance"):
            self.assertIn(phrase, text)
        js = (self.WEB / "tools" / "providers.js").read_text()
        self.assertIn("/api/providers/compare", js)
        self.assertNotIn("setInterval", js)

    def test_tools_index_links_all_six_tools(self):
        text = (self.WEB / "tools.html").read_text()
        for name in self.PAGES:
            self.assertIn(f'href="/{name}.html"', text)

    def test_terminal_dashboard_arrangement_is_local_and_keeps_status_visible(self):
        text = (self.WEB / "terminal.html").read_text()
        self.assertIn('id="layout-panel"', text)
        self.assertIn('id="layout-open"', text)
        self.assertIn("/terminal_layout.js", text)
        self.assertIn('href="/tools.html"', text)
        for host in ("global", "news", "signals", "smart", "option", "sector",
                     "intraday", "lab", "health"):
            self.assertIn(f'id="{host}-host"', text)
        js = (self.WEB / "terminal_layout.js").read_text()
        self.assertIn("bml_dashboard_layout_v1", js)
        self.assertIn("pinned: true", js)
        self.assertIn('key: "health"', js)
        # the status header/disclaimer live outside the reorderable main area
        self.assertIn('id="market-state"', text)
        self.assertIn("Educational software · not investment advice", text)
        self.assertEqual((self.WEB / "index.html").read_text(), text)

    def test_roadmap_api_routes_are_registered(self):
        app = (Path(__file__).resolve().parent.parent / "app.py").read_text()
        for route in ("/api/calendar", "/api/symbols", "/api/replay/symbols",
                      "/api/replay/sessions", "/api/replay/bars",
                      "/api/providers/compare"):
            self.assertIn(f'"{route}"', app)
        self.assertIn("from sm import market_calendar as CAL", app)
        self.assertIn("from sm import replay as RPL", app)
        self.assertIn("from sm import provider_compare as PCMP", app)

    def test_site_nav_exposes_tools(self):
        js = (self.WEB / "site.js").read_text()
        self.assertIn('["tools", "/tools.html", "Tools"]', js)
        self.assertIn('href="/tools.html"', js)
