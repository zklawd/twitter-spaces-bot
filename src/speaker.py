"""
Phase 3: Twitter Space Speaker
Uses browser automation + virtual audio to speak in Spaces.

Architecture:
1. PulseAudio creates a virtual microphone (sink)
2. ElevenLabs TTS outputs to this virtual mic
3. Puppeteer controls browser with mic set to virtual device
4. Browser joins Space as speaker
"""

import asyncio
import subprocess
import os
from typing import Optional
from dataclasses import dataclass
from pathlib import Path
import tempfile


@dataclass  
class VirtualAudioDevice:
    """Virtual audio device info"""
    sink_name: str
    source_name: str
    monitor_name: str


class PulseAudioManager:
    """
    Manages PulseAudio virtual devices for audio routing.
    """
    
    def __init__(self):
        self.virtual_mic: Optional[VirtualAudioDevice] = None
        
    async def setup(self) -> VirtualAudioDevice:
        """Create virtual audio devices."""
        
        # Start PulseAudio if not running
        await self._run_cmd(["pulseaudio", "--start", "--exit-idle-time=-1"])
        
        # Create a null sink (virtual speaker)
        # Audio played to this sink can be captured
        sink_name = "virtual_speaker"
        await self._run_cmd([
            "pactl", "load-module", "module-null-sink",
            f"sink_name={sink_name}",
            "sink_properties=device.description=VirtualSpeaker"
        ])
        
        # The null sink automatically creates a monitor source
        # This monitor acts as a virtual microphone
        monitor_name = f"{sink_name}.monitor"
        
        # Create a virtual source that mirrors the monitor
        source_name = "virtual_mic"
        await self._run_cmd([
            "pactl", "load-module", "module-remap-source",
            f"source_name={source_name}",
            f"master={monitor_name}",
            "source_properties=device.description=VirtualMicrophone"
        ])
        
        self.virtual_mic = VirtualAudioDevice(
            sink_name=sink_name,
            source_name=source_name,
            monitor_name=monitor_name
        )
        
        return self.virtual_mic
    
    async def play_audio(self, audio_path: str):
        """Play audio file to virtual speaker (will be picked up by virtual mic)."""
        await self._run_cmd([
            "paplay",
            f"--device={self.virtual_mic.sink_name}",
            audio_path
        ])
    
    async def play_audio_bytes(self, audio_data: bytes, sample_rate: int = 22050):
        """Play raw audio bytes to virtual speaker."""
        # Write to temp file and play
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            # Write WAV header + data
            import wave
            with wave.open(f.name, 'wb') as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)  # 16-bit
                wav.setframerate(sample_rate)
                wav.writeframes(audio_data)
            
            await self.play_audio(f.name)
            os.unlink(f.name)
    
    async def cleanup(self):
        """Remove virtual devices."""
        if self.virtual_mic:
            # Unload modules (simplified - should track module IDs)
            await self._run_cmd(["pactl", "unload-module", "module-null-sink"], ignore_errors=True)
            await self._run_cmd(["pactl", "unload-module", "module-remap-source"], ignore_errors=True)
    
    async def _run_cmd(self, cmd: list, ignore_errors: bool = False):
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0 and not ignore_errors:
            raise RuntimeError(f"Command failed: {' '.join(cmd)}\n{stderr.decode()}")
        return stdout.decode()


class TTSEngine:
    """
    Text-to-speech using ElevenLabs.
    """
    
    def __init__(self, api_key: str, voice_id: str = "21m00Tcm4TlvDq8ikWAM"):
        self.api_key = api_key
        self.voice_id = voice_id
        self._client = None
    
    def setup(self):
        from elevenlabs import ElevenLabs
        self._client = ElevenLabs(api_key=self.api_key)
    
    async def synthesize(self, text: str) -> bytes:
        """Convert text to speech, return audio bytes."""
        # ElevenLabs SDK is sync, run in executor
        loop = asyncio.get_event_loop()
        audio = await loop.run_in_executor(
            None,
            lambda: self._client.generate(
                text=text,
                voice=self.voice_id,
                model="eleven_turbo_v2_5"
            )
        )
        
        # Collect audio bytes
        audio_bytes = b"".join(audio)
        return audio_bytes
    
    async def synthesize_stream(self, text: str):
        """Stream TTS audio (for lower latency)."""
        loop = asyncio.get_event_loop()
        
        def generate():
            return self._client.generate(
                text=text,
                voice=self.voice_id,
                model="eleven_turbo_v2_5",
                stream=True
            )
        
        audio_stream = await loop.run_in_executor(None, generate)
        
        for chunk in audio_stream:
            yield chunk


class BrowserController:
    """
    Controls browser to join Twitter Space as speaker.
    Uses Puppeteer via Node.js subprocess.
    """
    
    def __init__(self, cookie_file: str, virtual_mic_name: str):
        self.cookie_file = cookie_file
        self.virtual_mic_name = virtual_mic_name
        self._process = None
    
    async def join_space_as_speaker(self, space_url: str):
        """
        Launch browser, join space, and request to speak.
        
        This requires:
        1. Node.js with puppeteer installed
        2. The browser to use the virtual mic as input device
        """
        # Create a Node.js script to control the browser
        script = self._generate_puppeteer_script(space_url)
        
        with tempfile.NamedTemporaryFile(mode='w', suffix='.mjs', delete=False) as f:
            f.write(script)
            script_path = f.name
        
        try:
            # Run the script with special Chrome flags for audio
            self._process = await asyncio.create_subprocess_exec(
                "node", script_path,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env={
                    **os.environ,
                    "PUPPETEER_EXECUTABLE_PATH": "/usr/bin/chromium-browser",
                }
            )
            
            # Wait for it to connect
            stdout, stderr = await self._process.communicate()
            
            if self._process.returncode != 0:
                raise RuntimeError(f"Browser failed: {stderr.decode()}")
                
            return True
            
        finally:
            os.unlink(script_path)
    
    def _generate_puppeteer_script(self, space_url: str) -> str:
        """Generate Puppeteer script to join Space."""
        return f'''
import puppeteer from 'puppeteer';
import fs from 'fs';

async function main() {{
    const browser = await puppeteer.launch({{
        headless: false,  // Need visible for audio permissions
        args: [
            '--use-fake-ui-for-media-stream',  // Auto-accept mic permission
            '--use-fake-device-for-media-stream',  // Use fake device
            '--use-file-for-fake-audio-capture=/tmp/tts_audio.wav',  // Audio file to use as mic
            '--allow-file-access',
            '--no-sandbox',
        ]
    }});
    
    const page = await browser.newPage();
    
    // Load Twitter cookies
    const cookieData = fs.readFileSync('{self.cookie_file}', 'utf8');
    // Parse Netscape cookies and set them
    // (simplified - real impl needs proper parsing)
    
    // Navigate to Space
    await page.goto('{space_url}');
    
    // Wait for Space to load
    await page.waitForSelector('[data-testid="audioSpacePlayer"]', {{timeout: 30000}});
    
    // Click "Request to speak" button
    const requestBtn = await page.$('[data-testid="requestToSpeak"]');
    if (requestBtn) {{
        await requestBtn.click();
        console.log('Requested to speak');
    }}
    
    // Keep browser open
    await new Promise(r => setTimeout(r, 3600000));  // 1 hour
    
    await browser.close();
}}

main().catch(console.error);
'''

    async def stop(self):
        if self._process:
            self._process.terminate()


class SpaceSpeaker:
    """
    High-level interface for speaking in Twitter Spaces.
    Coordinates TTS, virtual audio, and browser.
    """
    
    def __init__(
        self,
        cookie_file: str,
        elevenlabs_key: str,
        voice_id: str = "21m00Tcm4TlvDq8ikWAM"
    ):
        self.audio_manager = PulseAudioManager()
        self.tts = TTSEngine(elevenlabs_key, voice_id)
        self.browser: Optional[BrowserController] = None
        self.cookie_file = cookie_file
    
    async def setup(self):
        """Initialize all components."""
        virtual_device = await self.audio_manager.setup()
        self.tts.setup()
        self.browser = BrowserController(
            self.cookie_file,
            virtual_device.source_name
        )
    
    async def join_space(self, space_url: str):
        """Join a Twitter Space as speaker."""
        await self.browser.join_space_as_speaker(space_url)
    
    async def speak(self, text: str):
        """Convert text to speech and play through virtual mic."""
        # Generate TTS
        audio_bytes = await self.tts.synthesize(text)
        
        # Play to virtual speaker (browser picks up from virtual mic)
        await self.audio_manager.play_audio_bytes(audio_bytes)
    
    async def cleanup(self):
        """Stop everything."""
        if self.browser:
            await self.browser.stop()
        await self.audio_manager.cleanup()


# Example usage
async def demo():
    speaker = SpaceSpeaker(
        cookie_file=os.environ.get("TWITTER_COOKIES", "cookies.txt"),
        elevenlabs_key=os.environ.get("ELEVENLABS_API_KEY")
    )
    
    await speaker.setup()
    
    space_url = "https://twitter.com/i/spaces/YOUR_SPACE_ID"
    await speaker.join_space(space_url)
    
    # Speak something
    await speaker.speak("Hello everyone! This is ZKlawd speaking from an automated agent.")
    
    # Keep running
    await asyncio.sleep(3600)
    
    await speaker.cleanup()


if __name__ == "__main__":
    asyncio.run(demo())
