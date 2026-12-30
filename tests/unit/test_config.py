import pytest

from app.config import ConfigError, Settings

GOOD = {"WORKER_API_TOKEN": "a1" * 20}


def test_defaults_are_safe():
    settings = Settings.from_env(GOOD)
    assert settings.max_concurrent_renders == 1
    assert settings.require_approval
    assert settings.render_device == "auto"


@pytest.mark.parametrize(
    "token",
    ["", "   ", "short", "${WORKER_API_TOKEN}", "REPLACE_WITH_A_LONG_RANDOM_SECRET_VALUE", "a" * 20 + " " + "b" * 20],
)
def test_refuses_to_start_without_a_real_token(token):
    with pytest.raises(ConfigError) as error:
        Settings.from_env({"WORKER_API_TOKEN": token})
    assert len(token.strip()) < 6 or token.strip() not in str(error.value)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("MAX_CONCURRENT_RENDERS", "0"),
        ("MAX_CONCURRENT_RENDERS", "1.5"),
        ("RENDER_DEVICE", "cuda"),
        ("REQUIRE_APPROVAL", "maybe"),
        ("PORT", "http"),
        ("STALL_TIMEOUT_SECONDS", "nan"),
    ],
)
def test_rejects_bad_values_by_name(name, value):
    with pytest.raises(ConfigError, match=name):
        Settings.from_env(GOOD | {name: value})


def test_empty_values_mean_default():
    assert Settings.from_env(GOOD | {"RENDER_DEVICE": "", "PORT": ""}).port == 8000
