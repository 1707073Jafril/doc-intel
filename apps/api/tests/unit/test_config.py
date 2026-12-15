import pytest
from pydantic import ValidationError

from app.core.config import Settings

STRONG = "k" * 32


def make(**kw):
    return Settings(_env_file=None, **kw)


def test_dev_allows_default_key():
    assert make(env="dev", api_keys=["dev-key"]).env == "dev"


@pytest.mark.parametrize("keys", [["dev-key"], ["Change-Me"], ["short"], [STRONG, "dev-key"], []])
def test_prod_rejects_weak_keys(keys):
    with pytest.raises(ValidationError):
        make(env="prod", api_keys=keys)


def test_prod_accepts_strong_keys():
    assert make(env="prod", api_keys=[STRONG]).api_keys == [STRONG]
