# ASTRION AI

ASTRION is a single-user career and productivity copilot built with FastAPI, SQLite, Gemini-compatible text generation, browser speech recognition, and a mobile wrapper.

## What is included
- Mission planning and public web research (Tavily key optional)
- Candidate profile and CV extraction (PDF, DOCX, TXT, MD)
- ATS board job discovery (Greenhouse, Lever, Ashby board slugs)
- CV tailoring, application packet preparation and application tracking
- Document upload and document-grounded Q&A
- Browser speech recognition, streamed Gemini answers and text-to-speech
- Private API access protected by HTTP Basic authentication

## Windows desktop build
1. Open **Actions → Build Windows EXE** in this repository.
2. Download the `ASTRION-Windows-EXE` artifact from a successful run.
3. Extract and run `ASTRION.exe`. Keep its console window open while using the app.
4. The first run prints the local login username/password. Save them.
5. Optional AI configuration: create `%USERPROFILE%\\ASTRION\\.env` with:
   ```env
   GEMINI_API_KEY=your_private_key
   GEMINI_MODEL=gemini-2.5-flash
   ```
   Restart ASTRION after changing this file. The local database is stored at `%USERPROFILE%\\ASTRION\\astrion.db`.

## Cloud access from phone (laptop can be off)
A hosted backend is required; the Android APK alone is not a cloud server. The included `deploy_oci_free.sh` is designed for an Oracle Cloud VM and Tailscale private HTTPS:
1. Create an Oracle Cloud Always Free VM running Ubuntu and connect to it by SSH.
2. Copy the repository to the VM and run `bash deploy_oci_free.sh`.
3. The script prompts for a private ASTRION username/password and Gemini API key. Keep these out of GitHub.
4. Sign the VM into your Tailscale account using `sudo tailscale up`, then enable HTTPS with `sudo tailscale serve --bg 8000`.
5. Run `tailscale serve status` and copy the resulting HTTPS URL.

This cloud step needs the owner's cloud account and device authorization; it cannot be completed from the public repository alone. Keep the VM's port 8000 private and use the Tailscale HTTPS address.

## Android APK
After the cloud backend is running:
1. Open **Actions → Build Android APK → Run workflow**.
2. Set `server_url` to the HTTPS Tailscale URL from the previous section.
3. Download the `ASTRION-Android-APK` artifact from the successful run.
4. Install Tailscale on the phone and sign in to the same tailnet before opening ASTRION. The app is configured for your private HTTPS backend.

The Android build deliberately requires a real HTTPS server URL; a placeholder or localhost URL would create an APK that cannot work when the laptop is off.

## Security and limitations
- Never commit `.env`, API keys, passwords, SQLite databases, or CVs.
- API routes require HTTP Basic authentication. The app shell and static assets are public; private data and AI endpoints are protected.
- Gemini text generation and streamed interview answers need a valid Gemini API key and available quota.
- Browser voice is turn-based speech recognition + streamed text + speech synthesis. It is not native full-duplex realtime audio.
- Job discovery only queries the configured public ATS board slugs; results must be checked on the employer's own careers page.
- External applications are prepared and tracked, not automatically submitted.
