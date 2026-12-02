"""Send one tiny request to the configured model API and say what is wrong if it fails.

    # PowerShell
    $env:ZAI_API_KEY = "..."           # GLM (or UPSTAGE_API_KEY / LLM_* -- see trendpulse/llm.py)
    python scripts/check_llm.py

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
    403: "이 키로 이 엔드포인트를 쓸 수 없습니다. Coding Plan 키라면 ZAI_BASE_URL=https://api.z.ai/api/coding/paas/v4 를 시험해 보세요.",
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
    body = llm.payload(prov, [{"role": "user", "content": "Reply with the single word: pong"}], temperature=0)
    body["max_tokens"] = 2048                      # reasoning models spend tokens before answering
    t0 = time.time()
    try:
        res = llm.post(f"{prov['base']}/chat/completions", prov["key"], body, timeout=prov["timeout"])
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        print(f"실패: HTTP {exc.code}\n{detail}")
        console = {"glm": "Z.ai 콘솔(API Keys, Standard API Key)", "solar": "Upstage 콘솔(console.upstage.ai/api-keys)"}
        hint = HINTS.get(exc.code, "").format(console=console.get(prov["name"], "API 제공사 콘솔")) or None
        if exc.code == 400 and "model" in detail.lower():
            hint = (f"모델 이름 '{prov['model']}'을 받지 않았습니다. "
                    "예: $env:ZAI_MODEL = \"glm-4.6\" 또는 \"glm-5.3-flash\" 로 바꿔 다시 실행하세요.")
        if hint:
            print("도움말:", hint)
        return 1
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"실패: 연결 오류 {exc}")
        return 1
    msg = res["choices"][0]["message"]
    print(f"성공: {time.time() - t0:.1f}초 · 답변 {json.dumps((msg.get('content') or '')[:80], ensure_ascii=False)}")
    usage = res.get("usage")
    if usage:
        print(f"토큰: 입력 {usage.get('prompt_tokens')} · 출력 {usage.get('completion_tokens')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
