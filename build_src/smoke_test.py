"""빌드 전에 서버가 이 운영체제에서 제대로 도는지 확인한다 (깃허브 Actions 에서 윈도우·맥 둘 다 실행).

- 맥처럼 자모가 풀린(NFD) 한글 파일 이름도 윈도우와 같은 이름(NFC)으로 보이는지
- 그 이름으로 파일을 받을 수 있는지
- 폴더 밖이나 PDF 가 아닌 파일은 막히는지
- 작곡가·태그 저장이 되는지
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 8799
BASE = f"http://127.0.0.1:{PORT}"

PDF = (b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
       b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
       b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >> endobj\n"
       b"trailer << /Root 1 0 R >>\n%%EOF")


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=5) as r:
        return r.status, r.read()


def status(path):
    try:
        return get(path)[0]
    except urllib.error.HTTPError as e:
        return e.code


def main():
    tmp = tempfile.mkdtemp()
    scores = os.path.join(tmp, "scores")
    data = os.path.join(tmp, "data")
    nfd_dir = unicodedata.normalize("NFD", "찬양")
    nfd_name = unicodedata.normalize("NFD", "고요한 밤") + ".pdf"
    os.makedirs(os.path.join(scores, nfd_dir))
    os.makedirs(data)
    with open(os.path.join(scores, nfd_dir, nfd_name), "wb") as f:
        f.write(PDF)
    with open(os.path.join(scores, "memo.txt"), "w") as f:
        f.write("not a score")
    with open(os.path.join(data, "config.json"), "w", encoding="utf-8") as f:
        json.dump({"name": "smoke", "folder": scores}, f, ensure_ascii=False)

    proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py"), "--no-browser",
                             "--port", str(PORT), "--data", data])
    try:
        for _ in range(50):
            assert proc.poll() is None, "서버가 시작하다 멈췄어요"
            try:
                info = json.loads(get("/api/info")[1])
                if info["count"]:
                    break
            except Exception:
                pass
            time.sleep(0.3)
        files = json.loads(get("/api/files")[1])["files"]
        assert len(files) == 1, files
        f = files[0]
        assert f["title"] == "고요한 밤", repr(f["title"])
        assert f["path"] == "찬양/고요한 밤.pdf", repr(f["path"])
        assert f["pages"] == 1, f

        quoted = "/file/" + urllib.parse.quote(f["path"])
        code, body = get(quoted)
        assert code == 200 and body.startswith(b"%PDF"), code
        assert status("/file/memo.txt") == 404
        assert status("/file/" + urllib.parse.quote("../data/config.json")) == 404

        req = urllib.request.Request(BASE + "/api/meta", method="POST",
                                     data=json.dumps({"path": f["path"], "composer": "Gruber",
                                                      "tags": ["성탄"]}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5).read()
        f = json.loads(get("/api/files")[1])["files"][0]
        assert f["composer"] == "Gruber" and f["tags"] == ["성탄"], f
        assert get("/")[0] == 200 and get("/tokens.css")[0] == 200 and get("/icon.png")[0] == 200
        print("smoke test ok on", sys.platform)
    finally:
        proc.terminate()
        proc.wait(timeout=10)


if __name__ == "__main__":
    main()
