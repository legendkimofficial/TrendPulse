"""Send one tiny request to the configured model API and say what is wrong if it fails.

    # PowerShell
    $env:ZAI_API_KEY = "..."           # GLM (or ANTHROPIC_API_KEY / UPSTAGE_API_KEY / LLM_* -- see trendpulse/llm.py)
    python scripts/check_llm.py
    $env:LLM_PROVIDER = "claude"       # several keys set: pick which one to check

Exit code 0 = the agent and the site panel can use the model, 1 = they will fall back to offline mode.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from trendpulse import llm  # noqa: E402

HINTS = {
    401: "키가 틀렸거나 만료됐습니다. {console}에서 키를 다시 확인하세요.",
    403: "이 키로 이 엔드포인트를 쓸 수 없습니다. {forbidden}",
    404: "주소가 틀렸습니다. ZAI_BASE_URL(또는 LLM_BASE_URL)이 .../v4 처럼 /chat/completions 앞까지인지 확인하세요.",
    429: "요청 한도나 잔액 문제입니다. 잠시 뒤 다시 하거나 Billing 페이지에서 잔액을 확인하세요.",
}


def main() -> int:
    prov = llm.provider()
    if prov is None:
        print("API 키가 없습니다. 예: $env:ZAI_API_KEY = \"...\"  (PowerShell)")
        return 1
    pub = llm.public(prov)
    print(f"공급자 {pub['label']} · 모델 {pub['model']} · 호스트 {pub['host']}")
    t0 = time.time()
    console = {"glm": "Z.ai 콘솔(API Keys, Standard API Key)", "solar": "Upstage 콘솔(console.upstage.ai/api-keys)",
               "claude": "Claude Console(Settings > API Keys)"}
    forbidden = {"glm": "Coding Plan 키라면 ZAI_BASE_URL=https://api.z.ai/api/coding/paas/v4 를 시험해 보세요.",
                 "claude": "키가 속한 워크스페이스에서 이 모델을 쓸 수 있는지 Console에서 확인하세요."}
    model_env = {"glm": "ZAI_MODEL", "claude": "ANTHROPIC_MODEL", "solar": "UPSTAGE_MODEL"}.get(prov["name"], "LLM_MODEL")
    try:
        # reasoning models spend tokens before answering, so leave room
        res = llm.chat(prov, "", [{"role": "user", "content": "Reply with the single word: pong"}],
                       temperature=0, effort="low", max_tokens=2048)
    except (urllib.error.HTTPError, llm.LLMError) as exc:
        status = exc.code if isinstance(exc, urllib.error.HTTPError) else exc.status
        detail = exc.read().decode("utf-8", errors="replace")[:500] if isinstance(exc, urllib.error.HTTPError) else str(exc)
        print(f"실패: HTTP {status}\n{detail}" if status else f"실패: {detail}")
        hint = HINTS.get(status, "").format(console=console.get(prov["name"], "API 제공사 콘솔"),
                                            forbidden=forbidden.get(prov["name"], "")) or None
        if status in (400, 404) and "model" in detail.lower():
            hint = (f"모델 이름 '{prov['model']}'을 받지 않았습니다. "
                    f"{model_env} 환경 변수로 다른 모델을 지정해 다시 실행하세요.")
        if hint:
            print("도움말:", hint)
        return 1
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"실패: 연결 오류 {exc}")
        return 1
    print(f"성공: {time.time() - t0:.1f}초 · 답변 {json.dumps(res['text'][:80], ensure_ascii=False)}")
    usage = res["usage"]
    if usage.get("input") is not None:
        print(f"토큰: 입력 {usage['input']} · 출력 {usage['output']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
