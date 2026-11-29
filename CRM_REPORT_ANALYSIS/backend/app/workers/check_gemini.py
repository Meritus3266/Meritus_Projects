"""Quick check that your Gemini key and model work. Needs no database.

    python -m app.workers.check_gemini

Sends four made up feedback messages and prints what the model says.
"""

import asyncio
import sys

import httpx

from app.core.config import get_settings
from app.services.gemini import GeminiClassifier, ProviderBlocked, ProviderMisconfigured, ProviderRejected, ProviderRetryable
from app.services.sentiment import InvalidModelOutput, parse_model_output

SAMPLES = [
    "Thank you, the agent was very helpful and solved my problem quickly.",
    "I have waited two weeks and nobody has called me back. This is unacceptable.",
    "I would like to know the office opening hours on Saturdays.",
    "The service was good but the app keeps crashing every time I log in.",
]


async def main() -> int:
    settings = get_settings()
    if not settings.gemini_api_key or not settings.gemini_model:
        print("Set GEMINI_API_KEY and GEMINI_MODEL in .env first.", file=sys.stderr)
        return 2
    async with httpx.AsyncClient() as http:
        ai = GeminiClassifier(settings, http)
        print(f"Model: {ai.model_label}   review threshold: {settings.review_confidence_threshold}\n")
        for text in SAMPLES:
            try:
                result = parse_model_output(await ai.classify(text), settings.review_confidence_threshold)
                print(f"{result.sentiment:9} confidence {result.confidence:.2f} review {result.review_required!s:5}  {text}")
            except (ProviderMisconfigured, ProviderBlocked, ProviderRejected, ProviderRetryable, InvalidModelOutput) as exc:
                print(f"PROBLEM ({type(exc).__name__}): {exc}   {text}")
                if isinstance(exc, ProviderMisconfigured):
                    return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
