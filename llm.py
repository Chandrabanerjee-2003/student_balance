"""Single place to create the LLM. Swap providers here without touching nodes."""
import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")


def get_llm(temperature: float = 0.0):
    from langchain_google_genai import ChatGoogleGenerativeAI

    if not os.getenv("GOOGLE_API_KEY"):
        raise RuntimeError(
            "GOOGLE_API_KEY not set. Get a free key at https://aistudio.google.com/apikey "
            "and put it in a .env file or your environment."
        )
    # Current Gemini models use fixed sampling and warn if temperature is passed,
    # so it's left out (the parameter stays for callers / other providers).
    return ChatGoogleGenerativeAI(model=DEFAULT_MODEL)
