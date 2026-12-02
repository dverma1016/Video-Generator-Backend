import os
import time

from app import config as config_module


def test_a_changed_env_file_is_picked_up_without_restarting(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("OPENAI_API_KEY=old-key\n", encoding="utf-8")
    monkeypatch.setattr(config_module, "ENV_FILES", (env,))
    monkeypatch.setitem(config_module.AppConfig.model_config, "env_file", (env,))
    monkeypatch.setattr(config_module, "_loaded", {"stamp": None, "config": None})
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    assert config_module.get_config().openai_api_key == "old-key"
    assert config_module.get_config() is config_module.get_config()  # unchanged file: same object, no re-reading
    env.write_text("OPENAI_API_KEY=new-key\n", encoding="utf-8")
    later = time.time() + 5
    os.utime(env, (later, later))
    assert config_module.get_config().openai_api_key == "new-key"
