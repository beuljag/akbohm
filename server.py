"""악보함 - 지정한 폴더의 PDF 악보를 곡명으로 찾고 같은 랜의 사람들과 공유한다.

실행: python server.py   (처음 한 번 폴더를 고르면 config.json 에 기억됨)
내 화면: http://localhost:8765
"""
import json
import mimetypes
import os
import re
import socket
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

def _arg(name, default):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv[:-1] else default


FROZEN = getattr(sys, "frozen", False)              # exe 로 묶여 실행 중인가
APP_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))   # 화면 파일 위치
IS_MAC = sys.platform == "darwin"
if not FROZEN:
    _default_data = APP_DIR
elif IS_MAC:                                        # 맥 앱: ~/Library/Application Support/악보함
    _default_data = os.path.expanduser("~/Library/Application Support/악보함")
else:                                               # 윈도우 exe: %APPDATA%\악보함
    _default_data = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "악보함")
DATA_DIR = _arg("--data", _default_data)            # 설정을 둘 곳 (시험용으로 바꿀 수 있음)
os.makedirs(DATA_DIR, exist_ok=True)
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
PORT = int(_arg("--port", 8765))
DISCOVERY_PORT = 8766
RESCAN_SECONDS = 60
PEER_TIMEOUT = 20
EXTS = {"pdf"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", "$RECYCLE.BIN", "System Volume Information"}


# ---------------------------------------------------------------- 저장 파일
def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


CONFIG = load_json(CONFIG_PATH, {})
CONFIG.setdefault("id", uuid.uuid4().hex)
CONFIG.setdefault("name", socket.gethostname().removesuffix(".local"))
CONFIG.setdefault("folder", "")
CONFIG.setdefault("manual_peers", [])
TK_LOCK = threading.Lock()


def save_config():
    save_json(CONFIG_PATH, CONFIG)


def nfc(s):
    """맥은 한글 파일 이름을 자모를 풀어(NFD) 저장한다. 윈도우와 맞추려고 늘 NFC 로 다룬다."""
    return unicodedata.normalize("NFC", s)


def pick_folder():
    """폴더 선택 창을 띄운다. 고른 경로 또는 '' 를 돌려준다."""
    if IS_MAC:     # 맥에서 tkinter 는 메인 스레드에서만 돌아서 osascript 를 쓴다
        start = CONFIG.get("folder") or os.path.expanduser("~")
        script = ('tell me to activate\n'
                  f'POSIX path of (choose folder with prompt "악보 PDF 가 있는 폴더를 고르세요" '
                  f'default location POSIX file "{start.replace(chr(34), "")}")')
        try:
            out = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=600)
        except Exception:
            return ""
        path = out.stdout.strip()
        return os.path.normpath(path) if out.returncode == 0 and path else ""
    with TK_LOCK:
        import tkinter
        from tkinter import filedialog
        root = tkinter.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askdirectory(title="악보 PDF 가 있는 폴더를 고르세요",
                                       initialdir=CONFIG.get("folder") or os.path.expanduser("~"))
        root.destroy()
        return os.path.normpath(path) if path else ""


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))   # 실제로 보내지는 않음
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


# ---------------------------------------------------------------- 색인
class Index:
    def __init__(self):
        self.lock = threading.Lock()
        self.files = []          # [{path, title, size, mtime}]
        self.real = {}           # NFC 경로 -> 디스크의 실제 경로
        self.scanned_at = 0
        self.scanning = False

    def scan(self):
        folder = CONFIG["folder"]
        if not folder or not os.path.isdir(folder):
            with self.lock:
                self.files, self.real = [], {}
            return
        self.scanning = True
        files, real = [], {}
        for dirpath, dirnames, filenames in os.walk(folder):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
            for fn in filenames:
                ext = fn.rsplit(".", 1)[-1].lower() if "." in fn else ""
                if ext not in EXTS:
                    continue
                full = os.path.join(dirpath, fn)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                disk_rel = os.path.relpath(full, folder).replace("\\", "/")
                rel = nfc(disk_rel)
                real[rel] = disk_rel
                files.append({"path": rel, "title": nfc(fn)[: -(len(ext) + 1)],
                              "size": st.st_size, "mtime": int(st.st_mtime)})
        with self.lock:
            self.files, self.real = files, real
            self.scanned_at = int(time.time())
        self.scanning = False


INDEX = Index()


def rescan_loop():
    while True:
        try:
            INDEX.scan()
        except Exception as e:
            print("색인 오류:", e)
        time.sleep(RESCAN_SECONDS)


# ---------------------------------------------------------------- 랜에서 서로 찾기
PEERS = {}   # id -> {id,name,host,port,seen}
PEERS_LOCK = threading.Lock()


def announce_loop():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    while True:
        msg = json.dumps({"app": "lanscore", "id": CONFIG["id"],
                          "name": CONFIG["name"], "port": PORT}).encode()
        try:
            s.sendto(msg, ("255.255.255.255", DISCOVERY_PORT))
        except OSError:
            pass
        time.sleep(5)


def add_peer(pid, name, host, port):
    if pid == CONFIG["id"]:
        return
    with PEERS_LOCK:
        PEERS[pid] = {"id": pid, "name": str(name)[:40], "host": host,
                      "port": int(port), "seen": time.time()}


def listen_loop():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("", DISCOVERY_PORT))
    except OSError as e:
        print("자동 찾기 포트를 열 수 없음:", e)
        return
    while True:
        try:
            data, (host, _) = s.recvfrom(4096)
            m = json.loads(data.decode())
            if m.get("app") == "lanscore":
                add_peer(m["id"], m.get("name", host), host, m.get("port", PORT))
        except Exception:
            continue


def manual_peer_loop():
    """직접 적어 넣은 주소(자동 찾기가 막힌 망용)에 주기적으로 물어본다."""
    while True:
        for addr in list(CONFIG.get("manual_peers", [])):
            host, _, port = addr.partition(":")
            port = int(port) if port.isdigit() else PORT
            try:
                with urllib.request.urlopen(f"http://{host}:{port}/api/info", timeout=3) as r:
                    info = json.loads(r.read().decode())
                add_peer(info["id"], info["name"], host, port)
            except Exception:
                pass
        time.sleep(8)


def live_peers():
    now = time.time()
    with PEERS_LOCK:
        for k in [k for k, p in PEERS.items() if now - p["seen"] > PEER_TIMEOUT]:
            del PEERS[k]
        return [dict(p) for p in PEERS.values()]


# ---------------------------------------------------------------- 웹 서버
class Handler(BaseHTTPRequestHandler):
    server_version = "LanScore/1.0"

    def log_message(self, *args):
        pass

    def is_local(self):
        return self.client_address[0] in ("127.0.0.1", "::1")

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(min(length, 1 << 20)) or b"{}")
        except Exception:
            return {}

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(u.query)
        p = u.path
        if p in ("/", "/index.html"):
            return self.send_static("index.html", "text/html; charset=utf-8")
        if p == "/tokens.css":
            return self.send_static("tokens.css", "text/css; charset=utf-8")
        if p in ("/favicon.ico", "/icon.png"):
            return self.send_static("icon.png", "image/png")
        if p == "/api/info":
            local = self.is_local()
            return self.send_json({
                "id": CONFIG["id"], "name": CONFIG["name"],
                "folder": os.path.basename(CONFIG["folder"]) if CONFIG["folder"] else "",
                "folder_full": CONFIG["folder"] if local else None,
                "count": len(INDEX.files), "scanned_at": INDEX.scanned_at,
                "scanning": INDEX.scanning, "is_local": local,
                "address": f"{lan_ip()}:{PORT}",
                "manual_peers": CONFIG["manual_peers"] if local else [],
            })
        if p == "/api/files":
            with INDEX.lock:
                return self.send_json({"id": CONFIG["id"], "files": INDEX.files})
        if p == "/api/peers":
            return self.send_json({"peers": live_peers()})
        if p == "/proxy":
            return self.proxy(qs.get("peer", [""])[0])
        if p.startswith("/file/"):
            return self.send_file(urllib.parse.unquote(p[len("/file/"):]), qs.get("dl") == ["1"])
        self.send_error(404)

    def do_POST(self):
        p = urllib.parse.urlparse(self.path)
        data = self.read_body()
        if not self.is_local():
            return self.send_json({"error": "이 컴퓨터에서만 바꿀 수 있어요"}, 403)
        if p.path == "/api/choose-folder":
            path = pick_folder()
            if path and path != CONFIG["folder"]:
                CONFIG["folder"] = path
                save_config()
                INDEX.scan()
            return self.send_json({"folder": CONFIG["folder"]})
        if p.path == "/api/rescan":
            INDEX.scan()
            return self.send_json({"count": len(INDEX.files)})
        if p.path == "/api/settings":
            if isinstance(data.get("name"), str) and data["name"].strip():
                CONFIG["name"] = data["name"].strip()[:40]
            if isinstance(data.get("manual_peers"), list):
                CONFIG["manual_peers"] = [str(x).strip() for x in data["manual_peers"]
                                          if str(x).strip()][:50]
            save_config()
            return self.send_json({"ok": True})
        self.send_error(404)

    def send_static(self, name, ctype):
        with open(os.path.join(APP_DIR, name), "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, rel, download):
        root = CONFIG["folder"]
        if not root:
            return self.send_error(404)
        rel = INDEX.real.get(nfc(rel), rel)
        base = os.path.realpath(root)
        full = os.path.realpath(os.path.join(root, rel))
        ext = full.rsplit(".", 1)[-1].lower()
        if not full.startswith(base + os.sep) or ext not in EXTS or not os.path.isfile(full):
            return self.send_error(404)
        size = os.path.getsize(full)
        start, end = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
        if m and size and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
            else:
                start = max(0, size - int(m.group(2)))
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(full)[0] or "application/pdf")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        fname = urllib.parse.quote(os.path.basename(full))
        self.send_header("Content-Disposition",
                         f"{'attachment' if download else 'inline'}; filename*=UTF-8''{fname}")
        self.end_headers()
        try:
            with open(full, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 16, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (ConnectionError, OSError):
            pass

    def proxy(self, pid):
        """다른 사람의 악보 목록을 대신 받아 온다 (자동으로 찾은 상대에게만)."""
        peer = next((p for p in live_peers() if p["id"] == pid), None)
        if not peer:
            return self.send_json({"error": "상대가 꺼져 있거나 찾을 수 없어요"}, 404)
        try:
            with urllib.request.urlopen(f"http://{peer['host']}:{peer['port']}/api/files", timeout=10) as r:
                out = r.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
        except Exception as e:
            self.send_json({"error": str(e)}, 502)


def start_server():
    """서버와 백그라운드 작업을 켠다. 포트가 이미 쓰이고 있으면 OSError."""
    save_config()
    httpd = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    for fn in (rescan_loop, announce_loop, listen_loop, manual_peer_loop):
        threading.Thread(target=fn, daemon=True).start()
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def main():
    for stream in (sys.stdout, sys.stderr):      # 영어 윈도우 콘솔에서도 한글 출력 때문에 죽지 않게
        if stream and hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if not CONFIG["folder"] or not os.path.isdir(CONFIG["folder"]):
        if "--no-browser" not in sys.argv:
            print("악보 폴더를 골라 주세요...")
            CONFIG["folder"] = pick_folder()
        if not CONFIG["folder"]:
            print("폴더를 고르지 않았어요. 화면에서 고를 수 있어요.")
    save_config()

    try:
        httpd = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    except OSError:
        print(f"{PORT} 포트가 이미 쓰이고 있어요. 이미 켜져 있는지 확인하세요.")
        return
    for fn in (rescan_loop, announce_loop, listen_loop, manual_peer_loop):
        threading.Thread(target=fn, daemon=True).start()

    print("=" * 52)
    print(f" 악보 폴더 : {CONFIG['folder'] or '(아직 없음)'}")
    print(f" 내 화면   : http://localhost:{PORT}")
    print(f" 다른 사람 : http://{lan_ip()}:{PORT}")
    print(" 끄려면 이 창을 닫으세요.")
    print("=" * 52)
    if "--no-browser" not in sys.argv:
        import webbrowser
        threading.Timer(1.0, lambda: webbrowser.open(f"http://localhost:{PORT}")).start()
    httpd.serve_forever()


if __name__ == "__main__":
    main()
