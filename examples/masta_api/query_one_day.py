import json

import requests

with requests.Session() as session:
    # Internal traffic should go through aTrust, without the environment proxy.
    session.trust_env = False
    response = session.post(
        "http://imdb.cssn.arpa:19098/app-api/biz/search/console/cache",
        headers={"Content-Type": "application/json;charset=UTF-8"},
        json={
            "epoch": ["2026-10-12 00:00:00", "2026-10-12 23:59:59"],
            "pageNo": 1,
            "pageSize": 1,
        },
        timeout=(5, 30),
        allow_redirects=False,
    )

response.raise_for_status()
result = response.json()
print(json.dumps(result, indent=2, ensure_ascii=False))
if result.get("code") != 0:
    raise SystemExit("MASTA API query failed.")
