import sys, os, time, tempfile, traceback, threading, json
sys.path.insert(0, os.path.abspath(sys.argv[1]))
os.environ["APPDATA"] = tempfile.mkdtemp()
T0 = time.monotonic()
def P(*a): print(f"{time.monotonic()-T0:7.3f}", *a, flush=True)
from lth_overlays import webview, obs, app as A
import http.server, socketserver, socket
if "notimeout" in sys.argv: obs._Handler.timeout = None
def err(self, request, addr): P("ERR", addr, traceback.format_exc()[-900:])
obs._Server.handle_error = err
g = obs._Handler.do_GET
def do_GET(self):
    P("GET", self.client_address[1], self.path.split("k=")[0], self.request_version, len(self.server._conns))
    f, st = self.wfile, self.path
    try:
        r = g(self); P("done", self.client_address[1], self.path.split("k=")[0]); return r
    except BaseException:
        P("RAISED", traceback.format_exc()[-600:]); raise
obs._Handler.do_GET = do_GET
s = obs._Handler._send
def _send(self, code, body=b"", *a, **k):
    try:
        r = s(self, code, body, *a, **k); P("sent", self.client_address[1], code, len(body)); return r
    except BaseException as e:
        P("SENDFAIL", self.client_address[1], self.path.split("k=")[0], code, len(body), repr(e), traceback.format_exc()[-500:]); raise
obs._Handler._send = _send
start = A.OverlayApp.start
def patched(self, *a, **k):
    start(self, *a, **k)
    from PySide6.QtCore import QTimer
    def studio():
        self.open_control_center(); self.control.go("stream"); self.control._pages["stream"].set_mode("studio")
    QTimer.singleShot(2500, studio)
    def look():
        v = self.control and self.control._pages["stream"].view
        if v:
            v.page().runJavaScript("(()=>{const f=document.getElementById('sc');const R=(w)=>w.performance.getEntriesByType('resource').filter(e=>!e.responseStatus).map(e=>[e.name.split('/').pop(),Math.round(e.startTime),Math.round(e.duration)]);return JSON.stringify([document.querySelectorAll('*').length,R(window),R(f.contentWindow)])})()", 0, lambda x: P("PAGE", x))
    self._l = QTimer(self); self._l.timeout.connect(look); self._l.start(3000)
    QTimer.singleShot(16000, lambda: os._exit(0))
A.OverlayApp.start = patched
sys.argv = sys.argv[:1]
A.main(["--demo"])
