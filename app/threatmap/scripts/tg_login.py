import argparse
import asyncio
import base64
import getpass
import io
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import qrcode
from telethon import TelegramClient
from telethon.errors import PasswordHashInvalidError, SessionPasswordNeededError
from telethon.sessions import StringSession

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from threatmap.config import Settings

ENV = Path(__file__).resolve().parents[1] / ".env"

PAGE = """<!doctype html><html lang="uk"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Threatmap login</title>
<style>
:root{--bg:#0f1115;--fg:#e8eaed;--muted:#9aa0a6;--card:#1a1d23;--accent:#4c8dff;--ok:#3ecf8e;--bad:#ff6b6b}
*{box-sizing:border-box}body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);
color:var(--fg);font:15px/1.5 -apple-system,system-ui,sans-serif;padding:16px}
.card{background:var(--card);border-radius:16px;padding:28px;max-width:380px;width:100%;text-align:center}
h1{font-size:18px;margin:0 0 4px}p{color:var(--muted);margin:0 0 18px}
#qr{width:260px;height:260px;border-radius:12px;background:#fff;display:block;margin:0 auto 14px}
form{display:none;gap:8px;flex-direction:column}input,button{font:inherit;padding:11px 12px;border-radius:10px;border:0}
input{background:#262a31;color:var(--fg)}button{background:var(--accent);color:#fff;cursor:pointer}
#status{font-weight:600}.ok{color:var(--ok)}.bad{color:var(--bad)}
ul{list-style:none;padding:0;margin:14px 0 0;text-align:left;font-size:13px}li{padding:2px 0}
</style></head><body><div class="card">
<h1>Threatmap userbot</h1><p>Telegram → Налаштування → Пристрої → Підключити пристрій</p>
<img id="qr" alt="QR"><div id="status">Завантаження…</div>
<form id="pw"><input type="password" id="password" placeholder="Пароль 2FA" autocomplete="current-password">
<button>Увійти</button></form><ul id="sources"></ul></div>
<script>
const $=id=>document.getElementById(id);
$('pw').onsubmit=async e=>{e.preventDefault();await fetch('/password',{method:'POST',body:$('password').value});
$('password').value='';};
async function tick(){try{const s=await (await fetch('/state')).json();
$('status').textContent=s.message;$('status').className=s.phase==='done'?'ok':(s.error?'bad':'');
$('qr').style.display=s.phase==='qr'&&s.qr?'block':'none';if(s.qr)$('qr').src='data:image/png;base64,'+s.qr;
$('pw').style.display=s.phase==='password'?'flex':'none';
$('sources').innerHTML=(s.sources||[]).map(x=>`<li class="${x.ok?'ok':'bad'}">${x.ok?'✓':'✗'} ${x.text}</li>`).join('');
if(s.phase!=='done'&&s.phase!=='failed')setTimeout(tick,1000);}catch{setTimeout(tick,2000);}}
tick();
</script></body></html>"""


def upsert(key: str, value: str, overwrite: bool = True) -> None:
    lines = ENV.read_text().splitlines() if ENV.exists() else []
    found = [i for i, line in enumerate(lines) if line.split("=", 1)[0] == key]
    if found and not overwrite:
        return
    if found:
        lines[found[0]] = f"{key}={value}"
    else:
        lines.append(f"{key}={value}")
    ENV.write_text("\n".join(lines) + "\n")
    ENV.chmod(0o600)


class Ui:
    def __init__(self, terminal: bool) -> None:
        self.terminal = terminal
        self.lock = threading.Lock()
        self.state: dict = {"phase": "connecting", "message": "Підключення до Telegram…", "qr": None, "sources": []}
        self.loop: asyncio.AbstractEventLoop | None = None
        self.passwords: asyncio.Queue[str] | None = None

    def set(self, **fields) -> None:
        with self.lock:
            self.state.update(fields)
        if self.terminal and "message" in fields:
            print(fields["message"], flush=True)

    def snapshot(self) -> bytes:
        with self.lock:
            return json.dumps(self.state).encode()

    def show_qr(self, url: str) -> None:
        qr = qrcode.QRCode(border=2, box_size=8)
        qr.add_data(url)
        if self.terminal:
            qr.print_ascii(invert=True)
        buf = io.BytesIO()
        qr.make_image().save(buf, format="PNG")
        self.set(phase="qr", qr=base64.b64encode(buf.getvalue()).decode(), message="Відскануйте QR (оновлюється кожні 30 с)", error=False)

    async def password(self, retry: bool) -> str:
        if self.terminal:
            return getpass.getpass("2FA password: ")
        self.set(phase="password", qr=None, error=retry,
                 message="Невірний пароль, спробуйте ще" if retry else "Увімкнено 2FA: введіть пароль")
        return await self.passwords.get()

    def submit(self, password: str) -> None:
        self.loop.call_soon_threadsafe(self.passwords.put_nowait, password)


def serve(ui: Ui, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path == "/":
                self._send(200, PAGE.encode(), "text/html; charset=utf-8")
            elif self.path == "/state":
                self._send(200, ui.snapshot(), "application/json")
            else:
                self._send(404, b"", "text/plain")

        def do_POST(self) -> None:
            if self.path != "/password":
                return self._send(404, b"", "text/plain")
            length = min(int(self.headers.get("Content-Length", 0)), 1024)
            ui.submit(self.rfile.read(length).decode("utf-8", "replace"))
            self._send(204, b"", "text/plain")

        def log_message(self, *args) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


async def login(ui: Ui, s: Settings) -> int:
    client = TelegramClient(StringSession(), s.tg_api_id, s.tg_api_hash)
    await client.connect()
    try:
        qr = await client.qr_login()
        while True:
            ui.show_qr(qr.url)
            try:
                await qr.wait(timeout=30)
                break
            except asyncio.TimeoutError:
                await qr.recreate()
            except SessionPasswordNeededError:
                retry = False
                while True:
                    try:
                        await client.sign_in(password=await ui.password(retry))
                        break
                    except PasswordHashInvalidError:
                        retry = True
                break
        me = await client.get_me()
        upsert("TG_SESSION_STRING", client.session.save())
        upsert("BOT_CHAT_ID", str(me.id), overwrite=False)
        ui.set(phase="checking", qr=None, error=False, message=f"Увійшли як id={me.id}. Перевіряю канали…")
        await client.get_dialogs()
        sources = []
        for name, ref in s.sources.items():
            try:
                entity = await client.get_entity(int(ref) if ref.lstrip("-").isdigit() else ref)
                sources.append({"ok": True, "text": f"{name}: {getattr(entity, 'title', ref)}"})
            except Exception as error:
                sources.append({"ok": False, "text": f"{name} ({ref}): {type(error).__name__}, вступіть у канал"})
            ui.set(sources=sources)
        missing = sum(not x["ok"] for x in sources)
        ui.set(phase="done", message=f"Готово, сесію збережено в .env" + (f"; недоступно каналів: {missing}" if missing else ""))
        if ui.terminal:
            for x in sources:
                print(("  ok   " if x["ok"] else "  FAIL ") + x["text"])
        return 0
    except Exception as error:
        ui.set(phase="failed", error=True, qr=None, message=f"Помилка: {type(error).__name__}: {error}")
        raise
    finally:
        await client.disconnect()


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--terminal", action="store_true", help="QR in the terminal instead of the web UI")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    s = Settings.from_env()
    if not (s.tg_api_id and s.tg_api_hash):
        print("TG_API_ID / TG_API_HASH missing in .env", file=sys.stderr)
        return 2
    ui = Ui(a.terminal)
    ui.loop, ui.passwords = asyncio.get_running_loop(), asyncio.Queue()
    server = None if a.terminal else serve(ui, a.port)
    if server:
        print(f"open http://127.0.0.1:{a.port}", flush=True)
    try:
        return await login(ui, s)
    finally:
        if server:
            await asyncio.sleep(3)
            server.shutdown()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
