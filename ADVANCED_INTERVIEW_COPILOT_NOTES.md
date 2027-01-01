# ASTRION Advanced Interview Copilot 4.1.0

## Included in this build
- Interview role, company, language and optional job-description controls.
- Live answer stream now includes the saved Profile CV and candidate facts in the Gemini prompt.
- Truthfulness guardrails: no invented tools, certifications, dates, metrics, CRAC/CRAH or cloud experience.
- Short spoken-answer style, sentence-by-sentence browser speech, interim transcript display.
- First-token and total response timing shown in the interface.
- Voice model can be overridden with `ASTRION_VOICE_MODEL`; otherwise `GEMINI_MODEL` is used.

## Important technical boundary
This is low-latency, turn-based browser speech recognition + Gemini text streaming + browser speech synthesis. It is NOT native full-duplex Gemini Live audio. Browser SpeechRecognition support, microphone permission, network, model access and API quota affect actual latency. Phone microphone requires HTTPS.

## Setup
1. Extract this ZIP into a new folder (keep the folder structure).
2. Copy `.env.example` to `.env` and add your own `GEMINI_API_KEY`. Preserve your existing working key/model if already configured.
3. Upload your latest CV in Profile & CV, then review/save the extracted text.
4. Start ASTRION, open Live Voice, choose the role/language, optionally paste the JD, and start the copilot.
5. Use the connection test first. Actual generation latency is shown after each question.

Use interview assistance only where permitted by the employer/interview rules. Do not deploy publicly without reviewing authentication, secrets, database backup and HTTPS configuration.
