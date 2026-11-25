"""Synthesise every fixed prompt sentence into the TTS cache, so the first real call is fast.
Spends credits once: about 17 requests per language. Already-cached sentences cost nothing.

  uv run python scripts/warm_prompts.py kn hi
"""

import sys

from paaludar import speech
from paaludar.ivr.scripts import PROMPTS
from paaludar.speech.prompt_cache import fixed_sentences

if __name__ == "__main__":
    sp = speech.speaker()
    fixed = fixed_sentences(PROMPTS)
    for lang in sys.argv[1:] or ["kn"]:
        for sentence in sorted(fixed[lang]):
            sp.speak(sentence, lang)
        print(f"{lang}: {len(fixed[lang])} sentences, {sp.misses} synthesised, {sp.hits} already cached")
