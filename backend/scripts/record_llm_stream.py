"""Record a real provider's synthesis stream as an NDJSON fixture (STREAM-011).

Usage (from backend/, dev stack env):

    bash ../.cursor/skills/contexto-browser-verification/scripts/dev-env.sh \
      python scripts/record_llm_stream.py --provider ollama --model llama3.2:1b \
        --prompt-file tests/fixtures/llm_streams/prompts/shopmax_pool.json --out ollama_llama_recorded

The prompt file holds `{"question": str, "evidence": [{"id", "source_name", "source_type", "snippet"}]}`.
Use ShopMax sample content only (data/shopmax-org-scenario); fixtures are committed.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from app.agents.synthesis import GROUNDING_RULE_EVIDENCE_ONLY, _build_llm_messages, _build_synthesis_prompt_streaming
from app.config import get_settings
from app.llm.factory import get_chat_llm_for_request

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "llm_streams"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--prompt-file", required=True, type=Path)
    parser.add_argument("--out", required=True, help="fixture name without extension")
    args = parser.parse_args()

    prompt = json.loads(args.prompt_file.read_text())
    settings = get_settings()
    llm = get_chat_llm_for_request(f"{args.provider}/{args.model}", settings)
    system, user = _build_synthesis_prompt_streaming(
        question=prompt["question"],
        evidence=prompt["evidence"],
        history_section="",
        attachment_section="",
        grounding_instruction=GROUNDING_RULE_EVIDENCE_ONLY,
        attachment_instruction="",
    )

    lines = [{"t": "meta", "provider": args.provider, "model": args.model, "source": "recorded"}]
    started = time.monotonic()
    for chunk in llm.stream(_build_llm_messages(system, user, [], settings)):
        text = chunk.content if isinstance(chunk.content, str) else str(chunk.content)
        if text:
            lines.append({"t": "chunk", "text": text, "ms": int((time.monotonic() - started) * 1000)})

    out = FIXTURES / f"{args.out}.ndjson"
    out.write_text("".join(json.dumps(line) + "\n" for line in lines))
    print(f"wrote {out} ({len(lines) - 1} chunks)")


if __name__ == "__main__":
    main()
