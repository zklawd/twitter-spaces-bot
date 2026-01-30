"""
Phase 1: Twitter Space Listener
Captures audio stream from a Twitter Space and transcribes in real-time.
"""

import asyncio
import subprocess
import os
import json
from typing import Optional, Callable, AsyncGenerator
from dataclasses import dataclass
from pathlib import Path


@dataclass
class SpaceInfo:
    """Information about a Twitter Space"""
    space_id: str
    title: str
    host_name: str
    state: str  # 'live' or 'ended'
    stream_url: Optional[str] = None


class SpaceListener:
    """
    Listens to a Twitter Space and provides audio stream.
    Uses twspace-dl under the hood.
    """
    
    def __init__(self, cookie_file: str):
        """
        Args:
            cookie_file: Path to Netscape format cookies file
        """
        self.cookie_file = cookie_file
        self._process: Optional[subprocess.Popen] = None
        
    async def get_space_info(self, space_url: str) -> SpaceInfo:
        """Get information about a Space without downloading."""
        # Use twspace-dl to get metadata
        cmd = [
            "twspace_dl",
            "-i", space_url,
            "-c", self.cookie_file,
            "-s",  # skip download
            "-m",  # write metadata
        ]
        
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()
        
        # Parse the metadata (twspace-dl outputs JSON)
        # This is a simplified version - real impl needs error handling
        try:
            # twspace-dl writes metadata to a file, we need to find it
            # For now, return placeholder
            return SpaceInfo(
                space_id=space_url.split("/")[-1],
                title="Unknown",
                host_name="Unknown", 
                state="live"
            )
        except Exception as e:
            raise RuntimeError(f"Failed to get space info: {e}")
    
    async def get_stream_url(self, space_url: str) -> str:
        """Get the HLS/master playlist URL for a Space."""
        cmd = [
            "twspace_dl",
            "-i", space_url,
            "-c", self.cookie_file,
            "-u",  # just output URL
        ]
        
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE
        )
        stdout, stderr = await proc.communicate()
        
        if proc.returncode != 0:
            raise RuntimeError(f"Failed to get stream URL: {stderr.decode()}")
        
        return stdout.decode().strip()
    
    async def stream_audio(
        self, 
        space_url: str,
        output_format: str = "wav",
        sample_rate: int = 16000
    ) -> AsyncGenerator[bytes, None]:
        """
        Stream audio from a Space in real-time.
        
        Args:
            space_url: Twitter Space URL
            output_format: Output audio format (wav, raw, mp3)
            sample_rate: Sample rate for output
            
        Yields:
            Audio chunks as bytes
        """
        # Get the stream URL
        stream_url = await self.get_stream_url(space_url)
        
        # Use ffmpeg to capture and convert the stream
        ffmpeg_cmd = [
            "ffmpeg",
            "-i", stream_url,
            "-f", output_format,
            "-ar", str(sample_rate),
            "-ac", "1",  # mono
            "-acodec", "pcm_s16le" if output_format == "wav" else "copy",
            "-"  # output to stdout
        ]
        
        self._process = await asyncio.create_subprocess_exec(
            *ffmpeg_cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL
        )
        
        # Read chunks and yield
        chunk_size = 4096
        while True:
            chunk = await self._process.stdout.read(chunk_size)
            if not chunk:
                break
            yield chunk
    
    def stop(self):
        """Stop the audio stream."""
        if self._process:
            self._process.terminate()
            self._process = None


class TranscriptionEngine:
    """
    Real-time speech-to-text using Deepgram.
    """
    
    def __init__(self, api_key: str):
        self.api_key = api_key
        self._client = None
    
    async def connect(self):
        """Initialize Deepgram connection."""
        from deepgram import DeepgramClient, LiveOptions
        
        self._client = DeepgramClient(self.api_key)
        
    async def transcribe_stream(
        self,
        audio_stream: AsyncGenerator[bytes, None],
        on_transcript: Callable[[str, str], None]
    ):
        """
        Transcribe an audio stream in real-time.
        
        Args:
            audio_stream: Async generator yielding audio chunks
            on_transcript: Callback(speaker_id, text) for each transcript
        """
        from deepgram import LiveOptions
        
        options = LiveOptions(
            model="nova-2",
            language="en",
            smart_format=True,
            diarize=True,  # Speaker identification
            interim_results=True,
            utterance_end_ms=1000,
        )
        
        connection = self._client.listen.live.v("1")
        
        @connection.on("transcript")
        def on_message(result):
            transcript = result.channel.alternatives[0].transcript
            if transcript:
                # Get speaker info if available
                speaker = "unknown"
                if hasattr(result, 'speaker'):
                    speaker = f"speaker_{result.speaker}"
                on_transcript(speaker, transcript)
        
        await connection.start(options)
        
        async for chunk in audio_stream:
            await connection.send(chunk)
        
        await connection.finish()


async def demo_listen(space_url: str, cookie_file: str, deepgram_key: str):
    """Demo: Listen to a space and print transcripts."""
    
    listener = SpaceListener(cookie_file)
    transcriber = TranscriptionEngine(deepgram_key)
    
    await transcriber.connect()
    
    def print_transcript(speaker: str, text: str):
        print(f"[{speaker}] {text}")
    
    audio_stream = listener.stream_audio(space_url)
    
    try:
        await transcriber.transcribe_stream(audio_stream, print_transcript)
    except KeyboardInterrupt:
        listener.stop()
        print("Stopped.")


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: python listener.py <space_url>")
        sys.exit(1)
    
    space_url = sys.argv[1]
    cookie_file = os.environ.get("TWITTER_COOKIES", "cookies.txt")
    deepgram_key = os.environ.get("DEEPGRAM_API_KEY")
    
    if not deepgram_key:
        print("Set DEEPGRAM_API_KEY environment variable")
        sys.exit(1)
    
    asyncio.run(demo_listen(space_url, cookie_file, deepgram_key))
