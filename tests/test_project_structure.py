from app.core.config import settings


def test_project_settings_are_loaded() -> None:
    assert settings.app_name
    assert settings.app_env
    assert settings.app_version
    assert settings.api_v1_prefix.startswith("/")
    assert settings.default_model
    assert settings.supported_model_list
