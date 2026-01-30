# Twitter Spaces Voice Bot

Live audio participation in Twitter Spaces - listen, understand, speak.

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                     Twitter Space (WebRTC/HLS)                  │
└─────────────────────────────────────────────────────────────────┘
                              │
                    ┌─────────┴─────────┐
                    ▼                   ▼
           ┌──────────────┐    ┌──────────────┐
           │   LISTENER   │    │   SPEAKER    │
           │  (twspace-dl │    │  (Browser +  │
           │   or HLS)    │    │  Virtual Mic)│
           └──────────────┘    └──────────────┘
                    │                   ▲
                    ▼                   │
           ┌──────────────┐    ┌──────────────┐
           │     STT      │    │     TTS      │
           │  (Deepgram)  │    │ (ElevenLabs) │
           └──────────────┘    └──────────────┘
                    │                   ▲
                    ▼                   │
           ┌─────────────────────────────────┐
           │         CONVERSATION           │
           │     (Claude / LLM Brain)       │
           └─────────────────────────────────┘
```

## Components

### 1. Listener (Capture Audio)
- **Option A**: twspace-dl for recording/streaming
- **Option B**: Direct HLS stream via Twitter API
- Output: Raw audio stream (AAC/MP3)

### 2. Speech-to-Text
- **Deepgram** for low-latency streaming STT
- Real-time transcription with speaker diarization
- ~300ms latency

### 3. Conversation Brain
- Context management (who said what)
- Turn detection (when to speak)
- Response generation (Claude)

### 4. Text-to-Speech
- **ElevenLabs** for quality voice
- Pre-generate common phrases
- Stream for longer responses

### 5. Speaker (Send Audio)
- **Browser automation** (Puppeteer + PulseAudio virtual devices)
- Join Space as speaker
- Route TTS audio to virtual microphone

## Setup

```bash
# Activate virtualenv
source venv/bin/activate

# Required env vars
export DEEPGRAM_API_KEY=xxx
export ELEVENLABS_API_KEY=xxx
export TWITTER_COOKIES=/path/to/cookies.txt  # Netscape format
```

## Phase 1: Listen Only
Just capture and transcribe a Space in real-time.

## Phase 2: Response Generation
Add LLM for generating responses, but don't speak yet.

## Phase 3: Full Participation
Browser automation to join as speaker and pipe audio.

## Status
- [x] Project setup
- [ ] Phase 1: Listen/Transcribe
- [ ] Phase 2: Response Gen
- [ ] Phase 3: Speaking
