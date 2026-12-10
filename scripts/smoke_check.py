"""部署冒烟：对已启动的服务核对健康检查与两处权限判定（需要先 seed）。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BASE_URL = os.getenv("VF_BASE_URL", "http://127.0.0.1:8137")


def main() -> int:
    from app import seed

    headers = {
        "X-User-Id": str(seed.user_id("E-1001")),
        "X-Site-Id": str(seed.site_id(seed.SITE_A_KEY)),
    }
    checks = [
        ("GET /healthz", "/healthz", 200),
        ("GET /__probe__/opp.demand.read", "/__probe__/opp.demand.read", 200),
        ("GET /__probe__/opp.demand.read/records", "/__probe__/opp.demand.read/records", 200),
        ("GET /__probe__/opp.assign", "/__probe__/opp.assign", 403),
    ]
    failures = 0
    with httpx.Client(base_url=BASE_URL, timeout=15) as client:
        for label, path, expected in checks:
            response = client.get(path, headers=headers)
            ok = response.status_code == expected
            failures += 0 if ok else 1
            verdict = "OK" if ok else "MISMATCH"
            print(f"{label}: 期望 {expected} 实际 {response.status_code} {verdict}")
            if path.endswith("records"):
                body = response.json()
                print(f"    记录数={body['count']} 范围={body['scope']} 站点={body['site']}")
            elif response.status_code == 403:
                print(f"    error={response.json().get('error')}")
        print(f"healthz: {client.get('/healthz').json()}")
    print("冒烟结果:", "全部符合预期" if failures == 0 else f"{failures} 项不符")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
