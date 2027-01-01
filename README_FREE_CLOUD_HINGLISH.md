# ASTRION FINAL — Laptop + Android (private cloud)

## What this package contains
- ASTRION web app and responsive mobile dashboard/PWA.
- Career job-board discovery, CV/JD assistance, job/application tracking, document tools, chat and voice features included in this build.
- Local Windows one-click setup using Python 3.12 and prebuilt wheels only (prevents the `pydantic-core` Rust/maturin build failure seen on Python 3.13).
- Docker deployment files and Oracle Cloud Always Free + Tailscale private access instructions.
- A database snapshot imported from the previously shared ASTRION archive. It may be older than the database currently on your laptop; keep the old folder until you migrate/verify your latest data.

## First run on Windows
1. Extract the ZIP fully (do not run it from inside the ZIP).
2. Open the extracted `ASTRION_FINAL_COMPLETE` folder.
3. Double-click **ASTRION_START_HERE.bat**. This is the only file you need to start with.
4. It creates a clean `.venv` with Python 3.12, updates pip, and installs binary wheels only. It does not compile Rust packages.
5. Gemini key is optional. Press Enter to use the offline dashboard/tracker. AI answers need a working Gemini API key and the provider's quota/terms.
6. Open `http://127.0.0.1:8000` if the browser does not open automatically. Keep the black terminal window open while using the local app.

The setup script may replace this package's `.venv` if it was created with Python 3.13. It does not delete the database or `.env`.

## Use on Android while the laptop is on (same Wi-Fi)
The local server must be running. On Windows CMD run `ipconfig`, find the active Wi-Fi IPv4 address, then on Android Chrome open `http://YOUR-PC-IP:8000`. Both devices must be on the same Wi-Fi. This is only a local-network option; it will not work when the laptop is off.

## Use on Android and laptop while the laptop is OFF (cloud)
Recommended architecture: **Oracle Cloud Always Free Ubuntu VM + Docker + Tailscale Serve**. The cloud VM, not the laptop, runs ASTRION. Tailscale Serve provides a private HTTPS URL for devices signed into your own tailnet.

1. Create an Oracle account at https://www.oracle.com/cloud/free/ . Choose only resources explicitly labelled **Always Free** in your home region. Account verification may request a card/phone; do not upgrade or create paid resources. Free VM capacity is not guaranteed in every region and idle compute can be reclaimed under Oracle's published policy.
2. Create an Ubuntu 24.04 ARM Ampere A1 VM in the home region, using no more than the Always Free allowance (up to 2 OCPUs and 12 GB RAM equivalent). If capacity is unavailable, try later; do not choose paid shapes.
3. Install Tailscale on the VM, Windows and Android from https://tailscale.com/download/ and sign all three into the same Personal tailnet. Tailscale Serve is private to that tailnet and requires HTTPS enabled.
4. Copy this extracted package to the Ubuntu VM. In its folder run:
   `chmod +x deploy_oci_free.sh && ./deploy_oci_free.sh`
   It installs Docker/Tailscale if missing, asks for a private ASTRION username/password (password 16+ characters), and optionally asks for a Gemini key. Leave the Gemini field blank for offline dashboard/tracker mode.
5. When the script finishes, run `sudo tailscale up` and complete the sign-in. Then run `sudo tailscale serve --bg 8000` and `tailscale serve status`. Open the generated `https://...ts.net` URL on laptop and Android with Tailscale connected. Sign in with the ASTRION credentials created during deployment.
6. On Android Chrome, use menu → **Install app** or **Add to Home screen**.

Do not expose port 8000 directly to the public internet. Do not use Cloudflare Quick Tunnel as the permanent solution: its hostname changes and it has no uptime guarantee; it also does not support SSE, which can affect streaming.

## Existing data migration
This ZIP contains a snapshot of the previously shared database, not a live copy of the database currently on your laptop. Keep your original ASTRION folder and database. After the cloud app is running, use `MIGRATE_ASTRION_DB_TO_CLOUD.py` from the original local ASTRION folder to send its `astrion.db` to the cloud using the one-time migration token printed by the cloud deploy script. Follow the prompts and verify your jobs/history before removing any old folder. Then remove `ASTRION_MIGRATION_TOKEN` from `/opt/astrion/.env` and restart the container.

## Free-tier / feature limits
- Oracle Always Free is subject to account verification, regional capacity and idle-instance reclamation. It is not a contractual uptime guarantee.
- Tailscale Serve is private to your tailnet, not a public website for everyone.
- Gemini API free quota and available models are controlled by Google and can change. No API key means offline dashboard/tracker features only, not generative AI answers.
- Browser voice input/output depends on browser and language support. This is not native low-latency Gemini Live/Realtime. Native realtime routes requiring OpenAI are unavailable without an OpenAI key.
- Web search integrations may require their own key. Job feeds depend on public ATS endpoints and their availability.
- This is a personal single-owner build, not a production multi-tenant SaaS with subscriptions/billing.

## Safety
- The original ASTRION archive included a `.env` file. This final ZIP deliberately excludes `.env`, secrets and `.venv`. If the Gemini key in the old archive was real, revoke/rotate it in Google AI Studio and use a fresh key only in the local `.env` or cloud prompt.
- Keep the original project and database until the new local/cloud setup and data migration are verified.


## Voice feature — important limitation
The included Voice Copilot is browser-based: Chrome/Edge speech recognition converts microphone speech to text, the Gemini API streams a text answer to the screen, and browser text-to-speech reads the answer aloud. It is not native full-duplex realtime audio. Gemini API access and quota are required for AI answers. Microphone access on a phone generally requires HTTPS; a plain local-network URL such as `http://PC-IP:8000` is not a secure origin, so mobile voice may be blocked even when the page itself opens.


## Voice feature — important reality check

The Voice tab uses browser speech recognition (Chrome/Edge) for microphone input, Gemini's server-side streaming text response for the answer, and browser text-to-speech for spoken output. The response text is also shown on screen as it streams. This is a practical browser-voice workflow, **not native full-duplex realtime audio**. It requires a working Gemini API key, internet access, browser microphone permission, and a secure context (HTTPS or localhost).

The code path and local app endpoints were smoke-tested in the build environment. A real Gemini voice round-trip and the microphone/speaker behavior on your own devices have **not** been verified because they require your private API key, your browser, and microphone permission. Response speed depends on network, Gemini quota/model availability, speech recognition, and device TTS; no fixed latency is promised.

## Safe update / data note

This archive includes a snapshot database from the supplied ASTRION files. It is not guaranteed to contain the newest database from your own laptop. Keep your existing ASTRION folder and `astrion.db` as a backup. Extract this package into a **new folder** first; do not overwrite the old folder. The setup script preserves an existing `.env` and database in the folder where it is run.
