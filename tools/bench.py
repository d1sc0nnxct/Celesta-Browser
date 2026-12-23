"""Speed check for a Celesta build: python tools/bench.py [path to celesta.exe] [more builds to compare...]

Page loading from a local server that answers like a real one (20 ms away, 96 files a page),
opening a new site, and Speedometer 3. It opens a real window: headless draws in software and distorts the numbers. Lower is better except for Speedometer.
"""
import http.server, shutil, statistics, sys, tempfile, threading, time
from pathlib import Path
from smoke import DIST, ROOT, Celesta, start

SPEEDOMETER = ROOT / "gecko/third_party/webkit/PerformanceTests/Speedometer3"
FILES = 32


class Site(http.server.SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css"}

    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(SPEEDOMETER), **k)

    def do_GET(self):
        if self.path == "/favicon.ico":
            return self.send_error(404)
        if not self.path.startswith("/site/"):
            return super().do_GET()
        time.sleep(0.02)
        name = self.path.split("?")[0].rsplit("/", 1)[-1]
        if name.endswith(".js"):
            body, kind = ("(function(){" + "var o={};for(var i=0;i<3000;i++)o['k'+i]=i*2;" * 8 + "})();").encode(), "text/javascript"
        elif name.endswith(".css"):
            body, kind = "".join(f".c{i} .d{i}{{color:#{i:03x};margin:{i % 7}px}}\n" for i in range(1500)).encode(), "text/css"
        elif name.endswith(".svg"):
            body, kind = b'<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40"><circle cx="20" cy="20" r="18"/></svg>', "image/svg+xml"
        else:
            q = self.path.split("?")[-1]
            body = ("<!doctype html><title>bench</title>"
                    + "".join(f"<link rel=stylesheet href='{i}.css?{q}'>" for i in range(FILES))
                    + "".join(f"<div class=c{i}><p class=d{i}>text {i}</p></div>" for i in range(3000))
                    + "".join(f"<img src='{i}.svg?{q}'><script src='{i}.js?{q}'></script>" for i in range(FILES))).encode()
            kind = "text/html"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=3600")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class Results(dict):
    def __setitem__(self, k, v):
        print(f"  {k:36} {v:8.1f}", flush=True)


PREFS = {"network.dns.localDomains": ",".join(f"s{i}.test" for i in range(20)), "network.trr.mode": 5}


def bench(exe, port):
    out = Results()
    profile = tempfile.mkdtemp(prefix="celesta-bench")
    try:
        # the first start of a new profile fills caches: time the later ones
        times = []
        for i in range(3):
            with Celesta(exe, headless=False, prefs=PREFS, profile=profile) as c:
                c.wait("the window", "return gBrowserInit?.delayedStartupFinished")
                window = time.perf_counter() - c.t0
                while not start(c, "return doc.body && !doc.body.classList.contains('loading') && !!doc.getElementById('sitecount')?.textContent"):
                    time.sleep(0.1)
                times.append((window, time.perf_counter() - c.t0))
                time.sleep(2)   # caches reach the disk
                if i == 2:
                    pages(c, port, out)
        out["window ready (s)"], out["start page ready (s)"] = (min(t) for t in zip(*times[1:]))
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def pages(c, port, out):
    c.js("gBrowser.selectedTab = gBrowser.addTrustedTab('about:blank'); return 1")
    c.cmd("Marionette:SetContext", value="content")
    handles = c.cmd("WebDriver:GetWindowHandles")
    c.cmd("WebDriver:SwitchToWindow", handle=(handles if isinstance(handles, list) else handles["value"])[-1])

    def load(url):
        c.cmd("Marionette:SetContext", value="content")
        t = time.perf_counter()
        c.cmd("WebDriver:Navigate", url=url)
        return (time.perf_counter() - t) * 1000
    load(f"http://s19.test:{port}/site/a?w")
    out["page load, new site (ms)"] = statistics.median(load(f"http://s{i}.test:{port}/site/a?{i}") for i in range(7))
    out["page load, same site (ms)"] = statistics.median(load(f"http://s1.test:{port}/site/a?x{i}") for i in range(7))
    out["page load, cached (ms)"] = statistics.median(load(f"http://s1.test:{port}/site/a?x{i}") for i in range(7))
    load(f"http://s18.test:{port}/index.html?iterationCount=2")
    c.js("document.querySelector('.start-tests-button').click(); return 1", chrome=False)
    try:
        out["Speedometer 3 (higher is better)"] = float(c.wait(
            "Speedometer", "const t = document.querySelector('#result-number')?.textContent; return parseFloat(t) > 0 && t", chrome=False, timeout=100))
    except RuntimeError as e:
        print("  ", e, c.js("return document.body.innerText.slice(0, 300)", chrome=False))


if __name__ == "__main__":
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for exe in sys.argv[1:] or [DIST]:
        print(exe)
        bench(exe, server.server_port)
