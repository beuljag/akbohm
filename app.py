"""악보함 앱 - 서버를 켜고 앱 창을 띄운 뒤, 작업 표시줄 트레이에 남아 공유를 계속한다.

창을 닫아도 트레이(시계 옆)에 남아서 다른 사람이 계속 볼 수 있다.
완전히 끄려면 트레이 아이콘 > 끝내기.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.request
import webbrowser

import server

URL = f"http://localhost:{server.PORT}"
WINDOW_PROFILE = os.path.join(server.DATA_DIR, "window")   # 앱 창 전용 브라우저 설정


def find_browser():
    """앱 창 모드(--app)를 지원하는 Edge 나 Chrome 을 찾는다."""
    cands = []
    if server.IS_MAC:
        for app in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"):
            for root in ("/Applications", os.path.expanduser("~/Applications")):
                cands.append(f"{root}/{app}.app/Contents/MacOS/{app}")
    for base in (os.environ.get("PROGRAMFILES(X86)"), os.environ.get("PROGRAMFILES"),
                 os.environ.get("LOCALAPPDATA")):
        if base:
            cands += [os.path.join(base, r"Microsoft\Edge\Application\msedge.exe"),
                      os.path.join(base, r"Google\Chrome\Application\chrome.exe")]
    cands += [shutil.which("msedge") or "", shutil.which("chrome") or ""]
    return next((c for c in cands if c and os.path.isfile(c)), None)


def open_window():
    exe = find_browser()
    if not exe:
        webbrowser.open(URL)
        return
    subprocess.Popen([exe, f"--app={URL}", f"--user-data-dir={WINDOW_PROFILE}",
                      "--window-size=1280,820", "--no-first-run", "--no-default-browser-check"],
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def already_running():
    try:
        with urllib.request.urlopen(URL + "/api/info", timeout=2) as r:
            return "id" in json.loads(r.read().decode())
    except Exception:
        return False


def message(text):
    try:
        if server.IS_MAC:
            subprocess.run(["osascript", "-e", f'display dialog "{text}" with title "악보함" buttons {{"확인"}}'])
        else:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, text, "악보함", 0x40)
    except Exception:
        print(text)


def open_path(path):
    if server.IS_MAC:
        subprocess.Popen(["open", path])
    else:
        os.startfile(path)


def run_tray():
    import pystray
    from PIL import Image

    icon_img = Image.open(os.path.join(server.APP_DIR, "icon.png"))

    def on_open(icon, item):
        open_window()

    def on_folder(icon, item):
        open_path(server.CONFIG["folder"]) if server.CONFIG.get("folder") else open_window()

    def on_quit(icon, item):
        icon.stop()

    def status(item):
        return f"내 주소: http://{server.lan_ip()}:{server.PORT}"

    menu = pystray.Menu(
        pystray.MenuItem("악보함 열기", on_open, default=True),
        pystray.MenuItem("악보 폴더 열기", on_folder),
        pystray.MenuItem(status, None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("끝내기 (공유도 멈춤)", on_quit),
    )
    pystray.Icon("akbohm", icon_img, "악보함 - 공유 중", menu).run()


def main():
    if already_running():          # 이미 켜져 있으면 창만 하나 더 연다
        open_window()
        return
    try:
        server.start_server()
    except OSError:
        message(f"{server.PORT} 포트를 다른 프로그램이 쓰고 있어 켤 수 없어요.")
        return
    threading.Timer(0.5, open_window).start()
    run_tray()


if __name__ == "__main__":
    main()
