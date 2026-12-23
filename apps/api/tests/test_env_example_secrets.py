"""`.env.example` 里的口令项必须留空 —— 预填任何值都等于让照抄的人用公开字符串当密钥。

不连库、不联网。跑法：
    cd apps/api && python -m pytest tests/test_env_example_secrets.py -q
"""
from pathlib import Path

import pytest

from app.services import setup_probe

ENV_EXAMPLE = Path(__file__).resolve().parents[3] / ".env.example"


def _values() -> dict[str, str]:
    out = {}
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip()
    return out


# 这几项留空都有着落：前两项由 api 首启自动生成，HUNTER_EXEC_KEY 回退到 HUNTER_INTERNAL_KEY
@pytest.mark.parametrize("name", ["JWT_SECRET", "HUNTER_INTERNAL_KEY", "HUNTER_EXEC_KEY"])
def test_secret_is_listed_but_blank(name):
    assert _values().get(name) == ""


def test_known_weak_samples_are_not_prefilled():
    weak = {setup_probe.WEAK_JWT_SAMPLE, setup_probe.WEAK_INTERNAL_SAMPLE}
    assert not weak & set(_values().values())
