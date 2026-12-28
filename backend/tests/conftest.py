from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.main import create_app  # noqa: E402
from app.services import weather_service  # noqa: E402
from tests.helpers import register  # noqa: E402


@pytest.fixture
def client(tmp_path):
    application = create_app(data_dir=tmp_path / "data", seed=True, enable_local_ai=False)
    with TestClient(application) as c:
        yield c


@pytest.fixture
def admin(client):
    data = register(client, "admin", "Admin12345", "测试管理员")
    return {
        "headers": {"Authorization": f"Bearer {data['token']}"},
        "token": data["token"],
        "user": data["user"],
    }


@pytest.fixture
def member(client, admin):
    data = register(client, "member", "Member12345", "普通成员")
    return {
        "headers": {"Authorization": f"Bearer {data['token']}"},
        "token": data["token"],
        "user": data["user"],
    }


@pytest.fixture
def fake_weather(monkeypatch):
    async def _fake_forecast(ctx, *, city, lat, lon, start_date, days=7, best_season=""):
        from datetime import date, timedelta

        start = date.fromisoformat(start_date) if start_date else date.today()
        out = []
        for i in range(max(1, min(days, 16))):
            d = start + timedelta(days=i)
            out.append({
                "date": d.isoformat(), "weekday": "周" + "一二三四五六日"[d.weekday()],
                "weather_code": 2, "weather": "多云", "icon": "cloud", "temp_max": 12.0, "temp_min": 3.0,
                "precipitation_probability": 15.0, "wind_speed_max": 10.0, "alerts": [],
                "advice": "适合城市漫步，出门前再看实时预报", "source": "open-meteo",
            })
        return {
            "city": city, "provider": "open-meteo", "source": "Open-Meteo 天气预报 API（测试替身）",
            "fetched_at": "2026-12-27T00:00:00Z", "forecast_available": True,
            "requested_start": start.isoformat(), "requested_end": (start + timedelta(days=len(out) - 1)).isoformat(),
            "days": out, "alerts": [], "notes": [], "warnings": [],
        }

    monkeypatch.setattr(weather_service, "get_forecast", _fake_forecast)
    return _fake_forecast
