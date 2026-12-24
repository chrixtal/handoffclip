# What's new

Versions before 1.8 are described in Traditional Chinese in `CHANGELOG.md`.

## v1.10 — 2026-12-24

**See how long each model takes before you transcribe**
- "Transcribe" now lists every model with its quality, the estimated time for this recording and whether it has to be downloaded. Your choice applies to this meeting only.
- "Compare…" next to the model box changes the model used for automatic transcription.
- The app records the real speed on your computer each time, so estimates get better. Models you have not used yet are marked with "*", which means a rough estimate.
- In our Mandarin Chinese tests, medium made the fewest errors. large-v3-turbo took as long as medium but was less consistent. We suggest medium for important meetings and small for everyday use.

**Add your own speech models**
- Click "Add model…" in the same window, then enter a Hugging Face name or choose a model folder on your computer.
- Models must be in faster-whisper (CTranslate2) format. If something is missing, you are told right away instead of when you transcribe.

## v1.9 — 2026-12-24

**New name: HandoffClip**
- The app was called Meeting Recorder. It now also makes issue reports and keeps track of what to fix after an acceptance test, so it has a name that covers all of that.
- Features, settings, speech models and earlier recordings stay the same. Just install the new version.
- Shortcuts on the desktop, in the Start menu and for opening at sign-in are renamed for you. If you pinned the old icon to the taskbar, pin the new one again.
- The program file is now HandoffClip.exe. To update a portable copy, copy the "data" and "Recordings" folders from the old folder to the new one.

## v1.8 — 2026-12-24

**The app now speaks English, Simplified Chinese and Japanese**
- Choose a language under Settings → Interface language, then restart the app. A new installation follows your Windows display language.
- Issue reports, meeting notes, the AI prompt, the installer and the portable guide all follow the interface language.
- Your earlier meetings, markers and issue reports keep working after you switch. A prompt you have edited is never replaced.
- The transcript language is a separate setting. Japanese and Simplified Chinese are new.
- Another language needs only one more translation file and no code changes. The README explains how.

**Issue reports fill in the original words for you**
- When the recording has a transcript, "Original words" starts with the lines from that part of the recording. You can edit them, and you still fill in the other fields yourself.
