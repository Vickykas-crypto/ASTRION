from pathlib import Path
import getpass, os, sqlite3, tempfile, requests
ROOT = Path(__file__).resolve().parent
SOURCE_DB = ROOT / "astrion.db"
if not SOURCE_DB.is_file(): raise SystemExit("astrion.db not found. Keep this script in your existing ASTRION_AI folder.")
base_url=input("ASTRION private HTTPS URL (from tailscale serve status): ").strip().rstrip("/")
if not base_url.startswith("https://"): raise SystemExit("Use the HTTPS Tailscale URL.")
username=input("ASTRION username: ").strip(); password=getpass.getpass("ASTRION password: "); token=getpass.getpass("Temporary migration token: ")
if not all((username,password,token)): raise SystemExit("All credentials are required.")
fd, backup_path=tempfile.mkstemp(prefix="astrion-migrate-",suffix=".db"); os.close(fd)
try:
  with sqlite3.connect(str(SOURCE_DB)) as source, sqlite3.connect(backup_path) as target: source.backup(target)
  with sqlite3.connect(backup_path) as check:
    if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok": raise SystemExit("Local database integrity failed; upload cancelled.")
  with open(backup_path,"rb") as db_file:
    response=requests.post(base_url+"/api/admin/import-database",auth=(username,password),headers={"X-ASTRION-MIGRATION-TOKEN":token},files={"file":("astrion.db",db_file,"application/octet-stream")},timeout=(20,180))
  try: result=response.json()
  except Exception: result={"detail":response.text[:400]}
  if not response.ok: raise SystemExit(f"Migration failed ({response.status_code}): {result}")
  print("SUCCESS:",result.get("message","Database migrated."))
  print("For security, remove ASTRION_MIGRATION_TOKEN from /opt/astrion/.env, then restart: cd /opt/astrion/app && sudo docker compose up -d")
finally:
  try: os.remove(backup_path)
  except OSError: pass
