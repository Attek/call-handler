from callhandler.settings import Settings


def test_defaults():
    s = Settings(
        database_url="postgresql://x",
        public_base_url="https://x",
        telnyx_api_key="k",
    )
    assert s.webhook_timeout_s == 5.0
    assert s.log_retention_days == 30
