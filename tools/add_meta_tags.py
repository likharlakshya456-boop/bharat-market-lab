"""Add Open Graph, Twitter card, canonical, and favicon meta tags to all pages.
Fixes bare titles and missing descriptions. Per-page title/description differ.
"""
from pathlib import Path
import re

WEB = Path("web")

# Per-page metadata: title, description
PAGE_META = {
    "about.html": {
        "title": "About the work · Bharat Market Lab",
        "desc": "What Bharat Market Lab is, how it is built, the data it trusts, its honest limitations and what is next.",
    },
    "automation.html": {
        "title": "Daily automation · Bharat Market Lab",
        "desc": "How the Bharat Market Lab paper trader runs its day: deep multi-factor screen, full-capital sizing, exit management every two minutes, flat by 15:15 IST. Paper only, MANUAL_ONLY.",
    },
    "calendar.html": {
        "title": "Market Calendar · Bharat Market Lab",
        "desc": "India-first market calendar: NSE equity and F&O session clocks, verified NSE holidays with provenance, next open and transition in IST. Educational software, not investment advice.",
    },
    "contact.html": {
        "title": "Contact · Bharat Market Lab",
        "desc": "Write to the builder of Bharat Market Lab — questions, data corrections, feature requests or a bug report.",
    },
    "control.html": {
        "title": "Control Centre · Bharat Market Lab",
        "desc": "Paper trading control centre: live positions, realised P&L, risk parameters and Dhan panel. Paper only, no real orders.",
    },
    "features.html": {
        "title": "Features · Bharat Market Lab",
        "desc": "Every page of Bharat Market Lab: live tape, smart-money structure, option chain, sector map, global cues, intraday and swing labs, paper trading and source health.",
    },
    "global.html": {
        "title": "Global Markets · Bharat Market Lab",
        "desc": "Global market cues that move India: world indices, currency, commodities and an impact score, refreshed from public sources.",
    },
    "glossary.html": {
        "title": "Glossary & Explainers · Bharat Market Lab",
        "desc": "Plain-language glossary for Bharat Market Lab: PCR, max pain, IV, OI, ORB, VWAP, FVG, BOS/CHoCH, breadth, freshness labels, global impact and session vocabulary.",
    },
    "health.html": {
        "title": "Source Health · Bharat Market Lab",
        "desc": "Feed freshness and provider health for every dataset: last success time, age, provider used and failure count. Honest stale/delayed/unavailable states.",
    },
    "index.html": {
        "title": "Bharat Market Lab · Indian Market Live",
        "desc": "An India-first market terminal: live Nifty, Bank Nifty and Sensex, sector breadth, smart-money structure, option chain, global cues and a paper-trading lab.",
    },
    "intraday.html": {
        "title": "Intraday Lab · Bharat Market Lab",
        "desc": "Intraday setups from the live 5m chart: liquidity sweeps, displacement and CHoCH structure. Manual only, no synthetic signals.",
    },
    "journal.html": {
        "title": "Private Journal · Bharat Market Lab",
        "desc": "Private, browser-local trading journal for Bharat Market Lab. Paper-only entries with an immutable market snapshot, local search, tags, CSV/JSON export and validated import.",
    },
    "lab.html": {
        "title": "Swing Lab · Bharat Market Lab",
        "desc": "Swing strategy backtests and signals: equity curves, win rate, drawdown and expectancy from cached historical sessions.",
    },
    "landing.html": {
        "title": "Indian Market Live · Bharat Market Lab",
        "desc": "An India-first market terminal: live Nifty, Bank Nifty and Sensex, a sector pulse, smart-money structure, option chain, global cues and a paper-trading lab.",
    },
    "news.html": {
        "title": "News Pulse · Bharat Market Lab",
        "desc": "Market news scored positive or negative, tagged with the stocks, sectors and macro drivers each headline touches.",
    },
    "option.html": {
        "title": "Option Lab · Bharat Market Lab",
        "desc": "Option chain view: PCR, Max Pain and the strike ladder for index options from live NSE data. F&O stock options unavailable from public sources and never invented.",
    },
    "pricing.html": {
        "title": "Pricing · Bharat Market Lab",
        "desc": "Simple pricing for Bharat Market Lab: free terminal and paper trading. No payments, no sign-in, no real orders — educational software only.",
    },
    "providers.html": {
        "title": "Provider Comparison · Bharat Market Lab",
        "desc": "Provider discrepancy view: like-for-like comparison of snapshots already in memory, documented tolerances, timestamp alignment and circuit-breaker states.",
    },
    "replay.html": {
        "title": "Historical Replay · Bharat Market Lab",
        "desc": "Historical replay of cached local sessions: complete exchange-grid sessions only, visible gaps, play/pause/step controls, journal note attachment.",
    },
    "sector.html": {
        "title": "Sector Map · Bharat Market Lab",
        "desc": "Sector rotation and relative strength: 23 watched sectors, 20 with priced constituents today. Bubble map of the Indian market.",
    },
    "smart.html": {
        "title": "Smart Money · Bharat Market Lab",
        "desc": "Smart-money structure: order blocks, FVG, BOS/CHoCH and sweep-displacement setups from the live tape.",
    },
    "terminal.html": {
        "title": "Live Terminal · Bharat Market Lab",
        "desc": "The Bharat Market Lab terminal: live index board, sector pulse, smart-money structure, option chain and paper trading in one view.",
    },
    "tools.html": {
        "title": "Market Tools · Bharat Market Lab",
        "desc": "Bharat Market Lab market tools: verified session calendar, local watchlists, historical replay, private journal, glossary and provider comparison.",
    },
    "tour.html": {
        "title": "Screenshot tour · Bharat Market Lab",
        "desc": "Real screenshots of the running Bharat Market Lab terminal — command centre, smart money, intraday, option lab, sector map, global markets, swing lab and control centre.",
    },
    "trades.html": {
        "title": "Paper Trade Ledger · Bharat Market Lab",
        "desc": "Bharat Market Lab paper trade ledger — every paper trade the daily options bot took, with instrument, strike, premium, stops and realised P&L. Paper only, no real orders.",
    },
    "watchlists.html": {
        "title": "Watchlists · Bharat Market Lab",
        "desc": "Local-only multi-symbol watchlists for Bharat Market Lab: quotes with source, time and freshness, browser storage, CSV/JSON export and validated import.",
    },
}

OG_IMAGE = "/og-1200x630.png"

META_BLOCK = """<link rel="canonical" href="{url}">
<link rel="icon" href="/favicon.svg">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="manifest" href="/manifest.webmanifest">
<meta name="theme-color" content="#0B5F44">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Bharat Market Lab">
<meta property="og:locale" content="en_IN">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{ogimage}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{title}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{title}">
<meta name="twitter:description" content="{desc}">
<meta name="twitter:image" content="{ogimage}">
"""

def process_page(fname):
    p = WEB / fname
    if not p.exists():
        print(f"  {fname}: NOT FOUND, skipping")
        return
    s = p.read_text(errors="ignore")
    before = s
    meta = PAGE_META[fname]
    title = meta["title"]
    desc = meta["desc"]
    url = f"https://bharat-market-lab.pages.dev/{fname}"

    # Fix bare titles
    s = re.sub(r'<title>[^<]*</title>', f'<title>{title}</title>', s, count=1)

    # Add or fix meta description
    desc_tag = f'<meta name="description" content="{desc}">'
    if '<meta name="description"' in s:
        s = re.sub(r'<meta name="description"[^>]*>', desc_tag, s, count=1)
    else:
        # Insert after <meta charset="utf-8"> or at start of head
        s = s.replace('<meta charset="utf-8">', f'<meta charset="utf-8">\n{desc_tag}', 1)

    # Remove existing canonical/og/twitter/favicon tags to avoid duplicates
    s = re.sub(r'<link rel="canonical"[^>]*>\n?', '', s)
    s = re.sub(r'<link rel="icon"[^>]*>\n?', '', s)
    s = re.sub(r'<link rel="apple-touch-icon"[^>]*>\n?', '', s)
    s = re.sub(r'<link rel="manifest"[^>]*>\n?', '', s)
    s = re.sub(r'<meta name="theme-color"[^>]*>\n?', '', s)
    s = re.sub(r'<meta property="og:[^>]*>\n?', '', s)
    s = re.sub(r'<meta name="twitter:[^>]*>\n?', '', s)

    # Insert the full meta block after the description tag
    block = META_BLOCK.format(url=url, title=title, desc=desc, ogimage=OG_IMAGE)
    s = s.replace(desc_tag, desc_tag + "\n" + block, 1)

    if s != before:
        p.write_text(s)
        print(f"  {fname}: updated")
    else:
        print(f"  {fname}: no change")

def main():
    for fname in sorted(PAGE_META.keys()):
        process_page(fname)

if __name__ == "__main__":
    main()
