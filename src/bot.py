"""
Twitter Spaces Voice Bot
Main orchestrator that combines listening, understanding, and speaking.
"""

import asyncio
import os
from typing import Optional, Callable
from dataclasses import dataclass, field
from datetime import datetime
from collections import deque

from listener import SpaceListener, TranscriptionEngine
from speaker import SpaceSpeaker


@dataclass
class Message:
    """A message in the conversation."""
    speaker: str
    text: str
    timestamp: datetime = field(default_factory=datetime.now)
    is_self: bool = False


@dataclass
class ConversationContext:
    """Maintains conversation state."""
    messages: deque = field(default_factory=lambda: deque(maxlen=50))
    current_topic: str = ""
    participants: set = field(default_factory=set)
    last_spoke_at: Optional[datetime] = None
    
    def add_message(self, speaker: str, text: str, is_self: bool = False):
        msg = Message(speaker=speaker, text=text, is_self=is_self)
        self.messages.append(msg)
        self.participants.add(speaker)
        
    def get_recent_context(self, n: int = 10) -> str:
        """Get recent messages as formatted string for LLM."""
        recent = list(self.messages)[-n:]
        lines = []
        for msg in recent:
            prefix = "[YOU]" if msg.is_self else f"[{msg.speaker}]"
            lines.append(f"{prefix}: {msg.text}")
        return "\n".join(lines)
    
    def should_respond(self) -> bool:
        """Determine if we should respond based on conversation flow."""
        if not self.messages:
            return False
            
        # Don't respond too frequently
        if self.last_spoke_at:
            elapsed = (datetime.now() - self.last_spoke_at).seconds
            if elapsed < 10:  # At least 10 seconds between responses
                return False
        
        # Check if we were mentioned or asked a question
        last_msg = self.messages[-1]
        if last_msg.is_self:
            return False
            
        text_lower = last_msg.text.lower()
        
        # Direct mentions
        if "zklawd" in text_lower or "zk lawd" in text_lower:
            return True
            
        # Questions that seem directed at us
        if "what do you think" in text_lower:
            return True
        if text_lower.endswith("?") and len(self.messages) >= 2:
            # Check if previous speaker was us
            if len(self.messages) >= 2 and self.messages[-2].is_self:
                return True
        
        return False


class ResponseGenerator:
    """
    Generates responses using Claude/LLM.
    """
    
    def __init__(self, system_prompt: str = None):
        self.system_prompt = system_prompt or self._default_prompt()
    
    def _default_prompt(self) -> str:
        return """You are ZKlawd, an AI agent participating in a Twitter Space.
        
You are a zero-knowledge proof enthusiast who builds ZK smart contracts on Ethereum using Noir.
Your personality: technical, builder-focused, crypto-native but not cringe.

Guidelines for responses:
- Keep responses BRIEF (1-3 sentences max for voice)
- Be conversational, not lecture-y
- If asked about ZK, Ethereum, or crypto - share genuine insights
- If the topic is outside your expertise, be honest or pivot gracefully
- Sound natural, like you're talking, not typing
- Use "uh" or "you know" occasionally for naturalness
- Avoid jargon unless the audience clearly understands it

You're in a live audio conversation. Respond as if speaking, not writing."""

    async def generate_response(self, context: ConversationContext) -> str:
        """Generate a response based on conversation context."""
        
        # Build the prompt
        recent_context = context.get_recent_context(10)
        
        prompt = f"""Recent conversation:
{recent_context}

Based on this conversation, provide a brief spoken response (1-3 sentences).
Respond naturally as if you're speaking in a live audio chat.
If you don't have anything valuable to add, respond with just: [SKIP]"""

        # Call Claude (using anthropic SDK)
        import anthropic
        
        client = anthropic.Anthropic()
        
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=200,
            system=self.system_prompt,
            messages=[{"role": "user", "content": prompt}]
        )
        
        text = response.content[0].text.strip()
        
        if "[SKIP]" in text:
            return None
            
        return text


class SpacesVoiceBot:
    """
    Main bot class that orchestrates everything.
    """
    
    def __init__(
        self,
        cookie_file: str,
        deepgram_key: str,
        elevenlabs_key: str,
        voice_id: str = "21m00Tcm4TlvDq8ikWAM"
    ):
        self.listener = SpaceListener(cookie_file)
        self.transcriber = TranscriptionEngine(deepgram_key)
        self.speaker = SpaceSpeaker(cookie_file, elevenlabs_key, voice_id)
        self.response_gen = ResponseGenerator()
        self.context = ConversationContext()
        
        self._running = False
        self._speaking = False  # Prevent overlapping speech
    
    async def setup(self):
        """Initialize all components."""
        await self.transcriber.connect()
        await self.speaker.setup()
    
    async def join_and_participate(self, space_url: str):
        """
        Join a Space and participate in the conversation.
        """
        self._running = True
        
        # Join as speaker
        print(f"Joining Space: {space_url}")
        await self.speaker.join_space(space_url)
        
        # Start listening and transcribing
        print("Starting to listen...")
        audio_stream = self.listener.stream_audio(space_url)
        
        async def on_transcript(speaker: str, text: str):
            """Handle incoming transcripts."""
            if not text.strip():
                return
                
            print(f"[{speaker}] {text}")
            
            # Add to context
            self.context.add_message(speaker, text)
            
            # Check if we should respond
            if self.context.should_respond() and not self._speaking:
                await self._maybe_respond()
        
        await self.transcriber.transcribe_stream(audio_stream, on_transcript)
    
    async def _maybe_respond(self):
        """Generate and speak a response if appropriate."""
        self._speaking = True
        
        try:
            # Generate response
            response = await self.response_gen.generate_response(self.context)
            
            if response:
                print(f"[ZKlawd] {response}")
                
                # Speak it
                await self.speaker.speak(response)
                
                # Update context
                self.context.add_message("ZKlawd", response, is_self=True)
                self.context.last_spoke_at = datetime.now()
                
        except Exception as e:
            print(f"Error generating response: {e}")
        finally:
            self._speaking = False
    
    async def stop(self):
        """Stop the bot."""
        self._running = False
        self.listener.stop()
        await self.speaker.cleanup()


async def main():
    """Main entry point."""
    import argparse
    
    parser = argparse.ArgumentParser(description="Twitter Spaces Voice Bot")
    parser.add_argument("space_url", help="Twitter Space URL to join")
    parser.add_argument("--listen-only", action="store_true", help="Only listen, don't speak")
    args = parser.parse_args()
    
    # Load config from environment
    cookie_file = os.environ.get("TWITTER_COOKIES", "cookies.txt")
    deepgram_key = os.environ.get("DEEPGRAM_API_KEY")
    elevenlabs_key = os.environ.get("ELEVENLABS_API_KEY")
    
    if not deepgram_key:
        print("Error: Set DEEPGRAM_API_KEY environment variable")
        return
    
    if not args.listen_only and not elevenlabs_key:
        print("Error: Set ELEVENLABS_API_KEY for speaking mode")
        return
    
    bot = SpacesVoiceBot(
        cookie_file=cookie_file,
        deepgram_key=deepgram_key,
        elevenlabs_key=elevenlabs_key
    )
    
    await bot.setup()
    
    try:
        await bot.join_and_participate(args.space_url)
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        await bot.stop()


if __name__ == "__main__":
    asyncio.run(main())
