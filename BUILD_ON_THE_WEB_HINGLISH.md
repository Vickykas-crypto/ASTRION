# ASTRION — Cloud Build Kit (Hinglish)

This package includes the existing ASTRION 4.1.1 backend/UI plus cloud CI workflows.

## Important reality check
- This is a **build kit**, not a precompiled APK or EXE.
- The Windows workflow can compile `ASTRION-Setup.exe` on a GitHub-hosted Windows runner.
- The Android workflow creates an APK wrapper around a **deployed HTTPS ASTRION server**. It does not embed the Python backend. Deploy the backend first and pass its HTTPS URL to the workflow.
- The APK requires network access to that server. It is not a fully offline standalone backend.
- Existing voice is browser speech recognition + Gemini streaming text + speech synthesis; it is turn-based, not native full-duplex live audio.

## Windows EXE build
1. Upload this folder to a private GitHub repository.
2. Open Actions → `Build Windows EXE` → Run workflow.
3. Wait for the green build result.
4. Open the workflow run → Artifacts → `ASTRION-Windows-EXE` and download.
5. Extract the artifact and run `ASTRION-Setup.exe`. It starts the local API and opens the browser. Keep the console window open while using it.

## Android APK build
1. First deploy the FastAPI backend from this folder to an HTTPS host. Configure `ASTRION_USERNAME`, a password of at least 16 characters, `GEMINI_API_KEY` (and optional `TAVILY_API_KEY`) as host secrets. Use persistent storage for `astrion.db`.
2. Confirm the deployed URL opens and the login works.
3. GitHub → Actions → `Build Android APK` → Run workflow.
4. Paste the deployed HTTPS URL in `server_url`.
5. Download `ASTRION-Android-APK` from Artifacts in the completed run.

## Updates
Commit code changes to GitHub and rerun the relevant workflow. APK updates distributed outside Play Store need a signed release process; this workflow currently emits a debug APK for testing, not a Play Store release.

## Security
Do not commit `.env`, API keys, passwords, database backups, or user CVs. The Windows local launcher generates a temporary local password and prints it in its console. Protect the computer and do not share that console output.
