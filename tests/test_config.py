"""The shipped config files load and only refer to version 1 abilities."""

from pathlib import Path

from bindu.config import PACKAGE_CONFIG_DIR, Config

import yaml

V1_ABILITIES = {
    "open_app", "open_url", "web_search", "press_keys", "type_text", "scroll",
    "media", "set_volume", "window", "wait", "system",
}


def _read(name):
    with (PACKAGE_CONFIG_DIR / name).open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def test_config_yaml_is_valid():
    config = Config.model_validate(_read("config.yaml"))
    assert config.llm.max_steps <= 8
    assert config.llm.host.startswith("http://127.0.0.1")


def test_apps_have_targets():
    apps = _read("apps.yaml")
    assert "notepad" in apps
    for name, app in apps.items():
        assert app["target"], name


def test_sites_are_https():
    sites = _read("sites.yaml")
    for name, url in sites.items():
        if name == "_search":
            for template in url.values():
                assert "{query}" in template
        else:
            assert url.startswith("https://"), name


def test_fast_commands_use_known_abilities():
    commands = _read("commands.yaml")
    assert commands
    for phrase, step in commands.items():
        assert phrase == phrase.lower(), phrase
        assert step["ability"] in V1_ABILITIES, phrase
        assert isinstance(step["args"], dict), phrase


def test_golden_set_uses_known_abilities():
    with open(Path(__file__).parent / "commands_golden.yaml", encoding="utf-8") as f:
        golden = yaml.safe_load(f)
    for case in golden:
        assert case["say"]
        assert len(case["plan"]) <= 8
        for step in case["plan"]:
            assert step["ability"] in V1_ABILITIES, case["say"]
