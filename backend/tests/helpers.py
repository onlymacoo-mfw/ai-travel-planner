from __future__ import annotations

from typing import Any

SAMPLE_PROMPT = (
    "我准备元旦和三个朋友去杭州玩三天，预算每人1500元，希望体验当地特色美食，"
    "不想去太商业化的网红景点，希望路线合理，不要每天走太多路。"
)


def register(client, username: str, password: str = "Password12345", display_name: str = "") -> dict[str, Any]:
    res = client.post("/api/auth/register", json={"username": username, "password": password, "display_name": display_name or username})
    assert res.status_code == 200, res.text
    return res.json()


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def create_trip(client, headers: dict[str, str], prompt: str = SAMPLE_PROMPT, constraints: dict[str, Any] | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"prompt": prompt, "use_ai": False}
    if constraints is not None:
        body["constraints"] = constraints
    res = client.post("/api/trips", headers=headers, json=body)
    assert res.status_code == 200, res.text
    return res.json()


def png_bytes(width: int = 8, height: int = 8, color: str = "teal") -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()
