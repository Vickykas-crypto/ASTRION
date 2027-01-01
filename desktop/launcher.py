import os, sys, threading, time, secrets, webbrowser
from pathlib import Path
import uvicorn
import app as astrion_app

ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
os.environ.setdefault('ASTRION_USERNAME', 'astrion')
if len(os.environ.get('ASTRION_PASSWORD', '')) < 16:
    os.environ['ASTRION_PASSWORD'] = secrets.token_urlsafe(24)
os.environ.setdefault('ASTRION_DB_PATH', str(Path.home() / 'ASTRION' / 'astrion.db'))
Path(os.environ['ASTRION_DB_PATH']).parent.mkdir(parents=True, exist_ok=True)

def run_server():
    os.chdir(ROOT)
    uvicorn.run(astrion_app.app, host='127.0.0.1', port=8765, log_level='warning')

threading.Thread(target=run_server, daemon=True).start()
time.sleep(2)
webbrowser.open('http://127.0.0.1:8765')
print('ASTRION is running at http://127.0.0.1:8765')
print('Login username:', os.environ['ASTRION_USERNAME'])
print('Login password:', os.environ['ASTRION_PASSWORD'])
try:
    while True: time.sleep(1)
except KeyboardInterrupt:
    pass
