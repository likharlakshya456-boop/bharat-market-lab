#!/usr/bin/env python
"""Bharat Market Lab -- always-live watchdog.

Keeps the local server and the Cloudflare quick tunnel healthy:
  1. local server down         -> restart com.bharatmarketlab.server
  2. public tunnel URL failing -> restart com.bharatmarketlab.tunnel,
     then record the new URL in data/live-url.txt

Runs every minute from LaunchAgent com.bharatmarketlab.watchdog, which
invokes this file with the project venv python (a launchd-spawned bash
gets "Operation not permitted" reading files under ~/Downloads due to
TCC; the venv python used by the server agent is not affected).

NOTE: quick-tunnel URLs are random per tunnel session. A permanent
address (e.g. indianmarketlive.com) needs a domain on Cloudflare +
a named tunnel -- see README "Always-live site".
"""
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

REPO = Path("/Users/lakshyalikhar/Downloads/bharat-market-lab-repo")
URL_FILE = REPO / "data" / "live-url.txt"
DOMAIN_FILE = REPO / "data" / "tunnel-domain.txt"
PAGES_MARKER = REPO / "data" / "pages-proxy.enabled"
PAGES_PENDING = REPO / "data" / "pages-origin.pending"
PAGES_SYNCED = REPO / "data" / "pages-origin.synced"
PAGES_PROJECT = "bharat-market-lab"
LOG_FILE = REPO / "data" / "watchdog.log"
TUNNEL_LOG = REPO / "data" / "tunnel.err.log"
LOCK_DIR = REPO / "data" / ".watchdog.lock"
UID_NOW = str(os.getuid())
URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def log(msg):
    try:
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


def http_code(url, timeout=10):
    # -4: this Mac's resolver sometimes returns IPv6-only answers for fresh
    # trycloudflare hosts and local curl then fails instantly (a false
    # negative that used to trigger pointless tunnel restarts).
    try:
        out = subprocess.run(
            ["curl", "-4", "-s", "-o", "/dev/null", "-w", "%{http_code}",
             "--max-time", str(timeout), url],
            capture_output=True, text=True, timeout=timeout + 5,
        )
        return out.stdout.strip() or "000"
    except Exception:
        return "000"


def tunnel_urls():
    try:
        text = TUNNEL_LOG.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    return URL_RE.findall(text)


def latest_tunnel_url():
    urls = tunnel_urls()
    return urls[-1] if urls else ""


def sync_pages_origin(origin):
    """Point the Cloudflare Pages /api proxy at the current public origin.

    Only runs when data/pages-proxy.enabled exists (created by
    ops/deploy_pages.sh setups). The origin URL is a public tunnel address
    already recorded in live-url.txt; it is never read from anywhere else.
    Failures are logged and never block tunnel recovery.
    """
    if not origin or not PAGES_MARKER.exists():
        return
    env = dict(os.environ)
    # launchd gives a minimal PATH; npx's `#!/usr/bin/env node` needs node.
    env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:" + env.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    # launchd provides no HOME, so wrangler looks for /.wrangler/cache (absent)
    # and every `pages secret put` fails -- leaving the Pages origin stale
    # forever. Pin HOME to the real user home so the cache/credentials resolve.
    env["HOME"] = str(Path.home())
    env["WRANGLER_HIDE_BANNER"] = "true"
    try:
        # Cloudflare Pages binds secrets at DEPLOY time, so a bare secret put
        # leaves the deployed Function on the old origin (530). The proven
        # recovery sequence is: explicit secret put FIRST, then a production
        # deploy so the new value is bound. Do the put here with HOME pinned
        # (launchd has none), then run the deploy script.
        npx = shutil.which("npx") or "/opt/homebrew/bin/npx"
        put = subprocess.run(
            [npx, "-y", "wrangler@latest", "pages", "secret", "put",
             "API_ORIGIN", "--project-name", PAGES_PROJECT],
            input=origin.rstrip("/") + "\n", capture_output=True, text=True,
            timeout=240, env=env,
        )
        if put.returncode != 0:
            PAGES_PENDING.write_text(origin, encoding="utf-8")
            err = (put.stderr or put.stdout or "").strip().splitlines()[-3:]
            log(f"pages origin secret put FAILED: {origin} :: {err}")
            return
        out = subprocess.run(
            ["bash", str(REPO / "ops" / "deploy_pages.sh"), "--production"],
            capture_output=True, text=True, timeout=300, env=env,
            cwd=str(REPO),
        )
        if out.returncode == 0:
            PAGES_SYNCED.write_text(origin, encoding="utf-8")
            try:
                PAGES_PENDING.unlink()
            except OSError:
                pass
            log(f"pages origin sync + redeploy ok: {origin}")
        else:
            PAGES_PENDING.write_text(origin, encoding="utf-8")
            err = (out.stderr or out.stdout or "").strip().splitlines()[-3:]
            log(f"pages origin sync + redeploy FAILED: {origin} :: {err}")
    except Exception as exc:
        log(f"pages origin sync failed ({origin}): {exc}")


def retry_pending_origin():
    """Re-attempt an origin sync that failed on a previous run.

    Without this, one transient wrangler/npm failure would leave the Pages
    proxy pointing at a dead tunnel URL until the next tunnel change.
    """
    if not PAGES_MARKER.exists() or not PAGES_PENDING.exists():
        return
    pending = PAGES_PENDING.read_text(encoding="utf-8").strip()
    synced = PAGES_SYNCED.read_text(encoding="utf-8").strip() if PAGES_SYNCED.exists() else ""
    if pending and pending != synced:
        sync_pages_origin(pending)


def kickstart(label):
    subprocess.run(
        ["launchctl", "kickstart", "-k", f"gui/{UID_NOW}/{label}"],
        capture_output=True, timeout=30,
    )


def acquire_lock():
    try:
        LOCK_DIR.mkdir()
    except FileExistsError:
        try:
            pid = int((LOCK_DIR / "pid").read_text().strip())
            os.kill(pid, 0)
            return False  # another watchdog is alive
        except Exception:
            pass
        shutil.rmtree(LOCK_DIR, ignore_errors=True)
        try:
            LOCK_DIR.mkdir()
        except OSError:
            return False
    except OSError:
        return False
    try:
        (LOCK_DIR / "pid").write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pass
    return True


def release_lock():
    # rmtree, not rmdir: the pid file inside would otherwise leave the
    # lock directory behind forever and deadlock every later run.
    shutil.rmtree(LOCK_DIR, ignore_errors=True)


def main():
    if not acquire_lock():
        return 0
    try:
        return run()
    finally:
        release_lock()


def run():
    # 0) a previous origin sync may have failed transiently -- retry it
    try:
        retry_pending_origin()
    except Exception as exc:
        log(f"pending origin retry skipped: {exc}")

    # 1) local server
    if http_code("http://127.0.0.1:8810/", 8) != "200":
        log("local server down -- restarting com.bharatmarketlab.server")
        kickstart("com.bharatmarketlab.server")
        time.sleep(6)
        if http_code("http://127.0.0.1:8810/", 8) != "200":
            log("local server still down after restart")
            return 1
        log("local server back up")

    # 2) public tunnel -- named tunnel (data/tunnel-domain.txt) takes
    #    precedence over quick tunnel.
    domain = ""
    try:
        domain = DOMAIN_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        pass

    if domain:
        target = f"https://{domain}/"
        if http_code(target, 10) == "200":
            return 0  # named tunnel healthy

        log(f"public tunnel failing (named domain {domain}) -- "
            f"restarting com.bharatmarketlab.tunnel")
        kickstart("com.bharatmarketlab.tunnel")
        # Named tunnel is fixed-address; no URL parsing needed. Poll
        # patiently for ~3 minutes until the edge accepts it.
        for _ in range(60):
            time.sleep(3)
            if http_code(target, 8) == "200":
                log(f"LIVE {target}")
                sync_pages_origin(target)
                return 0
        log("named tunnel did not come up within ~3 minutes")
        return 1

    # Quick-tunnel fallback: accept either the newest URL in the tunnel log
    # or the recorded one.
    recorded = ""
    try:
        recorded = URL_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    latest = latest_tunnel_url()
    for cand in (latest, recorded):
        if cand and http_code(cand + "/", 10) == "200":
            if cand != recorded:
                try:
                    URL_FILE.write_text(cand, encoding="utf-8")
                except OSError:
                    pass
                log(f"live URL updated to {cand}")
                sync_pages_origin(cand)
            return 0

    log(f"public tunnel failing (recorded {recorded or 'none'}, "
        f"latest {latest or 'none'}) -- restarting com.bharatmarketlab.tunnel")
    try:
        before = len(TUNNEL_LOG.read_text(encoding="utf-8", errors="ignore").splitlines())
    except OSError:
        before = 0
    kickstart("com.bharatmarketlab.tunnel")

    # A fresh quick-tunnel URL can take a minute or more to become
    # reachable at the edge (creation requests sometimes retry),
    # so poll patiently for ~3 minutes.
    for _ in range(60):
        time.sleep(3)
        new_url = ""
        try:
            lines = TUNNEL_LOG.read_text(encoding="utf-8", errors="ignore").splitlines()
            found = URL_RE.findall("\n".join(lines[before:]))
            new_url = found[-1] if found else ""
        except OSError:
            pass
        if not new_url:
            new_url = latest_tunnel_url()
        if new_url and http_code(new_url + "/", 8) == "200":
            try:
                URL_FILE.write_text(new_url, encoding="utf-8")
            except OSError:
                pass
            log(f"LIVE {new_url}")
            sync_pages_origin(new_url)
            return 0

    log("tunnel restart did not come up within ~3 minutes")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
