ASTRION CLOUD BUILD KIT

This is NOT a compiled APK or EXE. It contains GitHub Actions workflows to build them on hosted runners.

Windows: GitHub Actions -> Build Windows EXE -> download ASTRION-Windows-EXE artifact.
Android: deploy FastAPI backend to HTTPS first, then Actions -> Build Android APK -> supply server_url -> download ASTRION-Android-APK artifact.

Android wrapper depends on the hosted server; it is not offline standalone. Read BUILD_ON_THE_WEB_HINGLISH.md before building.
