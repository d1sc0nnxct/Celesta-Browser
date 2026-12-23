"""Smoke test for a Celesta build. Run it before every release:

    python tools/smoke.py [path to celesta.exe]

Starts the build headless on a throwaway profile and drives it over Marionette.
Exits 1 if anything fails. Without a path it tests gecko/obj-ff/dist/bin.
"""
import contextlib, http.server, json, os, shutil, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "gecko/obj-ff/dist/bin/celesta.exe"

SYSTEM_PAGES = [
    "preferences", "addons", "config", "support", "processes", "about", "license", "memory", "networking",
    "telemetry", "cache", "buildconfig", "compat", "third-party", "url-classifier", "sessionrestore",
    "welcomeback", "crashes", "serviceworkers", "webrtc", "unloads", "keyboard", "profiles", "policies", "logins",
]


class Celesta:
    """One running browser, driven over Marionette."""

    def __init__(self, exe=DIST, prefs=None, headless=True, env=None, profile=None, args=()):
        self.own_profile = profile is None
        self.profile = profile or tempfile.mkdtemp(prefix="celesta-smoke")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        user = {"marionette.port": port, "browser.startup.page": 1, "browser.startup.homepage": "about:newtab", **(prefs or {})}
        Path(self.profile, "user.js").write_text("".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in user.items()))
        self.t0 = time.perf_counter()
        self.proc = subprocess.Popen(
            [str(exe), "--marionette", *(["--headless"] if headless else []), "-no-remote", "-profile", self.profile, *args],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env={**os.environ, "MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1", "MOZ_CRASHREPORTER_DISABLE": "1", **(env or {})})
        self.buf, self.n = b"", 0
        for _ in range(240):
            try:
                self.sock = socket.create_connection(("127.0.0.1", port), 1)
                break
            except OSError:
                if self.proc.poll() is not None:
                    raise RuntimeError(f"browser exited with {self.proc.returncode}")
                time.sleep(0.25)
        else:
            self.proc.kill()
            raise RuntimeError("browser did not open its test port")
        self.sock.settimeout(120)
        self._read()
        self.cmd("WebDriver:NewSession", capabilities={"alwaysMatch": {}})
        self.cmd("WebDriver:SetTimeouts", script=90000, pageLoad=60000)

    def _read(self):
        while b":" not in self.buf:
            self._recv()
        size, self.buf = self.buf.split(b":", 1)
        while len(self.buf) < int(size):
            self._recv()
        msg, self.buf = self.buf[:int(size)], self.buf[int(size):]
        return json.loads(msg)

    def _recv(self):
        data = self.sock.recv(65536)
        if not data:
            raise RuntimeError("browser closed the connection")
        self.buf += data

    def cmd(self, name, **args):
        self.n += 1
        msg = json.dumps([0, self.n, name, args]).encode()
        self.sock.sendall(str(len(msg)).encode() + b":" + msg)
        _, _, err, value = self._read()
        if err:
            raise RuntimeError(err["message"])
        return value

    def js(self, code, *args, chrome=True):
        """Runs the body of an async function; chrome: in the browser window, else in the page."""
        self.cmd("Marionette:SetContext", value="chrome" if chrome else "content")
        r = self.cmd("WebDriver:ExecuteAsyncScript", args=list(args), newSandbox=True, script=(
            "const done = arguments[arguments.length - 1];"
            "(async (...args) => {" + code + "})(...arguments).then(v => done({ v }), e => done({ e: e + '\\n' + e.stack }));"))["value"]
        if "e" in r:
            raise RuntimeError(r["e"])
        return r.get("v")

    def wait(self, what, code, *args, chrome=True, timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            if v := self.js(code, *args, chrome=chrome):
                return v
            time.sleep(0.2)
        raise RuntimeError("timed out waiting for " + what)

    def close(self):
        with contextlib.suppress(Exception):
            self.cmd("Marionette:Quit", flags=["eForceQuit"])
        try:
            self.proc.wait(20)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.sock.close()
        if self.own_profile:
            shutil.rmtree(self.profile, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def start(c, code):
    """Runs code in the start page on screen. It sits in a browser of its own over the tabs, out of Marionette's reach."""
    return c.js("""
      const all = [...document.querySelectorAll("browser")].filter(b => /^about:(home|newtab)/.test(b.currentURI?.spec || ""));
      const b = all.find(b => b.currentURI.spec.endsWith("#Celesta-live")) || all[0];
      if (!b) return null;
      const mm = b.messageManager;
      return new Promise((resolve, reject) => {
        const name = "smoke" + Math.random();
        mm.addMessageListener(name, function got({ data }) {
          mm.removeMessageListener(name, got);
          "e" in data ? reject(new Error(data.e)) : resolve(data.v);
        });
        const body = `(async () => { const win = content.wrappedJSObject, doc = win.document; ${args[0]} })()
          .then(v => sendAsyncMessage("${name}", { v }), e => sendAsyncMessage("${name}", { e: String(e) }));`;
        mm.loadFrameScript("data:application/javascript;charset=utf-8," + encodeURIComponent(body), false);
      });
    """, code)


class Site(http.server.BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self):
        Site.hits += self.path == "/"
        body = b"<!doctype html><title>smoke site</title><h1>hello</h1>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        with contextlib.suppress(ConnectionError):   # a load cut short
            self.wfile.write(body)

    def log_message(self, *_):
        pass


def start_page(c):
    c.wait("the start page to finish loading", "return true")
    end = time.time() + 90
    while time.time() < end:
        r = start(c, "return doc.body && !doc.body.classList.contains('loading') && doc.getElementById('sitecount')?.textContent;")
        if r:
            sites = int("".join(ch for ch in r if ch.isdigit()))
            assert sites > 1_000_000, f"only {sites} sites on the map"
            return f"{sites:,} sites, {time.perf_counter() - c.t0:.1f} s after launch"
        time.sleep(0.3)
    raise AssertionError("the start page never finished loading: " + str(start(c, """
        return JSON.stringify([win.location.href, doc.body?.className, doc.hidden, win.performance.getEntriesByType("mark").slice(-3).map(m => m.name)]);""")))


def system_pages(c):
    bad = c.js("""
      const VAR = "--Celesta-on-accent";
      const themed = b => !b.isRemoteBrowser ? (b.contentDocument?.documentElement ? getComputedStyle(b.contentDocument.documentElement).getPropertyValue(VAR) : "") : new Promise(resolve => {
        const name = "smoke" + Math.random();
        b.messageManager.addMessageListener(name, function got({ data }) { b.messageManager.removeMessageListener(name, got); resolve(data); });
        setTimeout(() => resolve(""), 1000);
        b.messageManager.loadFrameScript("data:application/javascript," + encodeURIComponent(
          `sendAsyncMessage("${name}", content.document.documentElement ? content.getComputedStyle(content.document.documentElement).getPropertyValue("${VAR}") : "")`), false);
      });
      const check = async page => {
        const tab = gBrowser.addTrustedTab("about:" + page), b = tab.linkedBrowser, end = Date.now() + 15000;
        let ok = false;
        while (!ok && Date.now() < end) {
          await new Promise(r => setTimeout(r, 200));
          ok = b.currentURI.spec != "about:blank" && !!(await themed(b));
        }
        const at = b.currentURI.spec;
        gBrowser.removeTab(tab);
        return ok ? [] : [at];
      };
      const bad = [], queue = [...args[0]];
      await Promise.all(Array.from({ length: 6 }, async () => { while (queue.length) bad.push(...await check(queue.shift())); }));
      return bad;
    """, SYSTEM_PAGES)
    assert not bad, "not themed: " + ", ".join(bad)
    return f"{len(SYSTEM_PAGES)} pages themed"


def importing(c):
    soon = int(time.time()) + 86400
    path = Path(c.profile, "cookies.txt")
    path.write_text(f"# Netscape HTTP Cookie File\n#HttpOnly_.smoke.example\tTRUE\t/\tTRUE\t{soon}\tsid\tabc\n")
    n = c.js("""
      const { CookiesFileMigrator } = ChromeUtils.importESModule("moz-src:///browser/components/migration/FileMigrators.sys.mjs");
      await new CookiesFileMigrator().migrate(args[0]);
      return Services.cookies.getCookiesFromHost("smoke.example", {}).length;
    """, str(path))
    assert n == 1, f"{n} cookies imported, expected 1"
    keys = c.js("""
      const { MigrationUtils } = ChromeUtils.importESModule("moz-src:///browser/components/migration/MigrationUtils.sys.mjs");
      return [...MigrationUtils.availableMigratorKeys, ...MigrationUtils.availableFileMigratorKeys ?? []];
    """)
    assert "chrome" in keys, f"importers registered: {keys}"
    return f"cookie file imported, {len(keys)} importers"


def open_site(c, url):
    c.js("gBrowser.selectedTab = gBrowser.addTrustedTab('about:newtab'); return 1")
    time.sleep(1)
    start(c, f"win.openURL({json.dumps(url)}); return 1;")
    c.wait("the site to open", "return gBrowser.selectedBrowser.currentURI.spec == args[0] && gBrowser.selectedBrowser.contentTitle == 'smoke site'", url, timeout=20)
    c.js("gBrowser.goBack(); return 1")
    c.wait("Back to return to the start page", "return /^about:(home|newtab)/.test(gBrowser.selectedBrowser.currentURI.spec)", timeout=20)
    return "dived into a site and came back"


def dive_loads(c, url):
    """The site must start loading while the dive still plays, once."""
    c.js("gBrowser.selectedTab = gBrowser.addTrustedTab('about:newtab'); return 1")
    time.sleep(1)
    Site.hits = 0
    c.js("""
      window.smokeDive = { t0: performance.now() };
      gBrowser.addProgressListener({ QueryInterface: ChromeUtils.generateQI(["nsIWebProgressListener", "nsISupportsWeakReference"]),
        onStateChange() { window.smokeDive.load ??= performance.now() - window.smokeDive.t0; } });
      return 1;
    """)
    start(c, f"win.openURL({json.dumps(url)}); return 1;")
    c.wait("the site to load", "return gBrowser.selectedBrowser.currentURI.spec == args[0]", url, timeout=20)
    c.wait("the start page to make way", "return document.querySelector('.Celesta-start')?.hidden !== false", timeout=10)
    assert Site.hits == 1, f"the site was asked for {Site.hits} times"
    ms = c.js("return Math.round(window.smokeDive.load)")
    assert ms < 700, f"loading began {ms} ms after the click"
    return f"loading begins {ms} ms after the click"


PERSONAL = """
  const wait = async (what, ok) => { for (let i = 0; i < 150; i++) { if (ok()) return; await new Promise(r => win.setTimeout(r, 100)); } throw new Error("no " + what); };
"""


def personal_galaxy(c):
    c.js("""
      const { PlacesUtils } = ChromeUtils.importESModule("resource://gre/modules/PlacesUtils.sys.mjs");
      await PlacesUtils.history.insertMany([{ url: "https://en.wikipedia.org/wiki/Star", visits: [{ date: new Date() }] }]);
      gBrowser.selectedTab = gBrowser.addTrustedTab("about:newtab"); return 1;
    """)
    time.sleep(1)
    start(c, PERSONAL + """
      win.eval("askPersonal()");
      await wait("visited mark", () => win.eval("[...personal.marks].some(([n, m]) => m === 1 && 'en.wikipedia.org'.endsWith(n.domain))"));
      win.eval("askPersonal({ favourite: 'github.com', on: true })");
      await wait("favourite", () => win.eval("personal.favourites.has('github.com')"));
      for (const site of ["github.com", "youtube.com"]) {
        win.eval(`askPersonal({ constellation: { name: "Smoke", site: "${site}" }, on: true })`);
        await wait("constellation of " + site, () => win.eval(`personal.constellations.some(c => c.sites.includes("${site}"))`));
      }
      win.eval("showOmnibox(400, 200)");
      const own = [...doc.querySelectorAll("#suggestions li.own")].map(li => li.textContent.replace(/\\s+/g, " "));
      win.eval("hideOmnibox()");
      if (own.length != 2 || !own[0].includes("Smoke") || !own[1].includes("github.com")) throw new Error("search box lists " + JSON.stringify(own));
    """)
    saved = json.loads(Path(c.profile, "celesta-galaxy.json").read_text())
    assert saved == {"favourites": ["github.com"], "constellations": [{"name": "Smoke", "sites": ["github.com", "youtube.com"]}]}, saved
    private = c.js("""
      const win = OpenBrowserWindow({ private: true });
      await new Promise(r => win.addEventListener("load", r, { once: true }));
      const actor = await new Promise((resolve, reject) => {
        let left = 100;
        const look = () => {
          const b = win.gBrowser?.selectedBrowser, a = /^about:(privatebrowsing|home|newtab)/.test(b?.currentURI?.spec || "") && b.browsingContext.currentWindowGlobal?.getActor("CelestaHome");
          a ? resolve(a) : left-- ? setTimeout(look, 100) : reject(new Error("no private start page"));
        };
        look();
      });
      const seen = await actor.personal(null);
      win.close();
      return seen.visited.length;
    """)
    assert private == 0, "a private window was given the history"
    return "visited, favourite and constellation marks; none of the history in a private window"


def keyboard(c):
    said = start(c, PERSONAL + """
      const map = doc.getElementById("map"), say = doc.getElementById("mapsay");
      // made in the page: an event made out here loses its key
      const send = (type, k) => win.eval(`document.activeElement.dispatchEvent(new ${type}Event("${type == "Keyboard" ? "keydown" : "contextmenu"}", { key: "${k}", bubbles: true, cancelable: true }))`);
      const key = (el, k) => send("Keyboard", k);
      map.focus();
      key(map, "ArrowRight");
      const first = say.textContent;
      key(map, "ArrowRight");
      if (!first || !say.textContent || say.textContent == first) throw new Error(`the arrow keys said "${first}", then "${say.textContent}"`);
      send("Mouse");
      const menu = doc.getElementById("ctxmenu");
      if (doc.activeElement?.getAttribute("role") != "menuitem") throw new Error("the menu did not take the focus");
      key(doc.activeElement, "ArrowDown");
      if (doc.activeElement.textContent != "Open in new tab") throw new Error("the menu is on " + doc.activeElement.textContent);
      key(doc.activeElement, "Escape");
      if (!menu.classList.contains("hidden") || doc.activeElement != map) throw new Error("Escape did not return to the map");
      key(map, "/");
      if (doc.activeElement?.id != "omni") throw new Error("slash did not open the search box");
      doc.activeElement.value = "youtube";
      win.eval('renderSuggestions("youtube")');
      key(doc.activeElement, "ArrowDown");
      const option = doc.getElementById(doc.activeElement.getAttribute("aria-activedescendant"));
      if (option?.getAttribute("aria-selected") != "true") throw new Error("the search box points at no suggestion");
      key(doc.activeElement, "Escape");
      return first;
    """)
    tabs = c.js("""
      const row = document.getElementById("Celesta-tabs"), first = row.querySelector("button");
      first.focus();
      first.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true, cancelable: true }));
      const moved = document.activeElement == row.querySelectorAll("button")[1];
      gBrowser.selectedBrowser.focus();
      await new Promise(r => setTimeout(r, 200));
      return [row.getAttribute("role"), moved, !!document.activeElement.closest?.(".Celesta-start")];
    """)
    assert tabs == ["tablist", True, True], f"tab bar role, arrow keys, focus on the live start page: {tabs}"
    return f'arrow keys say "{said}"'


def hidden_page_rests(c):
    """The new-tab page made ready for the next tab draws nothing: its animations once kept the GPU busy in every window."""
    c.js("NewTabPagePreloading.maybeCreatePreloadedBrowser(window); return 1")
    time.sleep(3)
    r = c.js("""
      const mm = gBrowser.preloadedBrowser.messageManager;
      return new Promise(resolve => {
        mm.addMessageListener("smoke-rest", ({ data }) => resolve(data));
        mm.loadFrameScript("data:application/javascript;charset=utf-8," + encodeURIComponent(`
          const d = content.document;
          sendAsyncMessage("smoke-rest", { url: d.URL, shown: [...d.body.children].filter(e => content.getComputedStyle(e).display != "none").length,
            running: d.getAnimations().filter(a => a.playState == "running").length });`), false);
      });
    """)
    assert r["url"] == "about:newtab" and not r["shown"] and not r["running"], f"the hidden page is at work: {r}"
    return "nothing drawn or animated"


def notice(c):
    r = c.js("""
      const root = document.documentElement, box = gNotificationBox;
      root.setAttribute("Celesta-bars-hidden", "true");
      const bar = await box.appendNotification("smoke", { label: "A notice", priority: box.PRIORITY_INFO_HIGH });
      await new Promise(r => setTimeout(r, 500));
      const at = bar.getBoundingClientRect(), nav = document.getElementById("nav-bar").getBoundingClientRect();
      const out = { hidden: root.hasAttribute("Celesta-bars-hidden"), width: at.width, gap: at.top - nav.bottom, room: innerWidth };
      bar.close();
      return out;
    """)
    assert not r["hidden"] and r["width"] < r["room"] / 2 and 1 <= r["gap"] <= 3, r
    return "raises the bars, fits its text"


def no_errors(c):
    """Script errors from Celesta's own files."""
    errors = c.js("""
      return Services.console.getMessageArray().filter(m => m instanceof Ci.nsIScriptError && !(m.flags & Ci.nsIScriptError.warningFlag)
        && /celesta/i.test(m.sourceName)).map(m => `${m.errorMessage} (${m.sourceName.split("/").pop()}:${m.lineNumber})`);
    """)
    assert not errors, "; ".join(dict.fromkeys(errors))
    return "no script errors"


def main():
    exe = Path(sys.argv[1]) if len(sys.argv) > 1 else DIST
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/"
    failed = 0
    with Celesta(exe) as c:
        print(c.js("return Services.appinfo.name + ' on Firefox ' + Services.appinfo.version"))
        for name, check in [("start page", start_page), ("site opening", lambda c: open_site(c, url)), ("dive", lambda c: dive_loads(c, url)),
                            ("personal galaxy", personal_galaxy), ("keyboard", keyboard), ("hidden page", hidden_page_rests), ("notice", notice), ("import", importing),
                            ("system pages", system_pages), ("errors", no_errors)]:
            try:
                print(f"PASS  {name}: {check(c)}", flush=True)
            except Exception as e:
                failed += 1
                print(f"FAIL  {name}: {e}", flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
