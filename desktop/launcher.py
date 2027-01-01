import os, sys, threading, time, secrets, webbrowser
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
USER_DIR = Path.home() / 'ASTRION'
USER_DIR.mkdir(parents=True, exist_ok=True)
load_dotenv(USER_DIR / '.env')
os.environ.setdefault('ASTRION_USERNAME', 'astrion')
if len(os.environ.get('ASTRION_PASSWORD', '')) < 16:
    os.environ['ASTRION_PASSWORD'] = secrets.token_urlsafe(24)
os.environ.setdefault('ASTRION_DB_PATH', str(USER_DIR / 'astrion.db'))

import uvicorn
import app as astrion_app

def run_server():
    os.chdir(ROOT)
    uvicorn.run(astrion_app.app, host='127.0.0.1', port=8765, log_level='warning')

threading.Thread(target=run_server, daemon=True).start()
time.sleep(2)
url = 'http://127.0.0.1:8765'
webbrowser.open(url)
print('ASTRION is running at', url)
print('Login username:', os.environ['ASTRION_USERNAME'])
print('Login password:', os.environ['ASTRION_PASSWORD'])
print('Optional Gemini key file:', USER_DIR / '.env')
print('Database:', os.environ['ASTRION_DB_PATH'])
try:
    while True: time.sleep(1)
except KeyboardInterrupt:
    pass
