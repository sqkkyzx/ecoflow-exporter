"""Offline configuration boundary tests. All device inputs are synthetic."""
import unittest
from unittest.mock import patch

from ecoflow_exporter.config import Config, ConfigError, ServerConfig


class TargetConfigTests(unittest.TestCase):
    def setUp(self):
        self.params = {
            "account": " +86 138 0000 0000 ",
            "sn": " r655test1234 ",
            "device_name": " ups-書房 ",
            "password": "  測試: $ + '  ",
        }
        self.env = {"ECOFLOW_" + key.upper(): value for key, value in self.params.items()}

    def test_probe_does_not_read_environment_or_files(self):
        settings = ServerConfig.from_env({
            "EXPORTER_LISTEN": "127.0.0.1", "EXPORTER_PORT": "9443",
            "ECOFLOW_STALE_SECONDS": "90", "ECOFLOW_READ_COOLDOWN_SECONDS": "10",
            "ECOFLOW_RECONNECT_MIN_SECONDS": "3", "ECOFLOW_RECONNECT_MAX_SECONDS": "55",
            "ECOFLOW_AUTH_RETRY_SECONDS": "120", "LOG_LEVEL": "warning",
            "EXPORTER_TLS_ENABLED": "true", "EXPORTER_ALLOW_LEGACY_QUERY": "true",
        })
        with patch.object(Config, "from_env", side_effect=AssertionError), \
                patch("ecoflow_exporter.config.env_secret", side_effect=AssertionError), \
                patch("ecoflow_exporter.config.env_int", side_effect=AssertionError):
            target = Config.from_probe(self.params, settings)
        self.assertEqual(target, Config("13800000000", self.params["password"], "R655TEST1234",
                                        "ups-書房", "api-cn.ecoflow.com", "127.0.0.1", 9443,
                                        90, 10, 3, 55, 120, "WARNING"))
        for value in (target.account, target.password, target.sn):
            self.assertNotIn(value, repr(target))

    def test_settings_and_target_env_keep_separate_scopes(self):
        # Server startup never reads device credentials. Standalone targets don't need TLS or pool settings.
        with patch("ecoflow_exporter.config.env_secret", side_effect=AssertionError):
            self.assertEqual(ServerConfig.from_env(self.env), ServerConfig())
        standalone = Config.from_env({**self.env, "EXPORTER_TLS_ENABLED": "invalid", "ECOFLOW_MAX_SESSIONS": "0"})
        self.assertEqual(standalone, Config.from_probe(self.params, ServerConfig()))

    def test_mqtt_credential_ttl_is_a_server_setting_shared_with_standalone_targets(self):
        key = "ECOFLOW_MQTT_CREDENTIAL_TTL_SECONDS"
        for env, expected in (({}, 86400), ({key: "0"}, 0), ({key: "3600"}, 3600), ({key: "604800"}, 604800)):
            with self.subTest(expected=expected):
                settings = ServerConfig.from_env(env)
                self.assertEqual(settings.mqtt_credential_ttl_seconds, expected)
                target = Config.from_probe(self.params, settings)
                self.assertEqual(target.mqtt_credential_ttl_seconds, expected)
                self.assertEqual(Config.from_env({**self.env, **env}), target)

    def test_probe_rejects_missing_credentials_without_fallback(self):
        with patch.dict("os.environ", self.env):
            for key in ("account", "password", "sn"):
                with self.subTest(key=key):
                    with self.assertRaises(ConfigError):
                        Config.from_probe({k: v for k, v in self.params.items() if k != key}, ServerConfig())
                    with self.assertRaises(ConfigError):
                        Config.from_probe({**self.params, key: ""}, ServerConfig())

    def test_probe_limits_utf8_bytes_without_stripping_password(self):
        password = "密" * 1365 + " "
        target = Config.from_probe({**self.params, "password": password}, ServerConfig())
        self.assertEqual(target.password, password)
        with self.assertRaises(ConfigError) as error:
            Config.from_probe({**self.params, "password": password + " "}, ServerConfig())
        self.assertNotIn("密", str(error.exception))

    def test_region_uses_effective_host_only(self):
        email = {**self.params, "account": "office@example.invalid"}
        settings = ServerConfig.from_env({"ECOFLOW_API_HOST": " API-E.ECOFLOW.COM "})
        self.assertEqual(Config.from_probe(email, settings).api_host, "api-e.ecoflow.com")
        cn = Config.from_probe({**self.params, "api_host": "API-CN.ECOFLOW.COM"}, settings)
        self.assertEqual(cn.account, "13800000000")
        self.assertEqual(settings.api_host, "api-e.ecoflow.com")
        for params, server in ((self.params, settings), (email, ServerConfig()),
                               ({**email, "api_host": "api.ecoflow.com.invalid"}, settings)):
            with self.assertRaises(ConfigError):
                Config.from_probe(params, server)

    def test_shared_environment_validation(self):
        for name, value in (("EXPORTER_PORT", "65536"), ("ECOFLOW_STALE_SECONDS", "9"),
                            ("ECOFLOW_READ_COOLDOWN_SECONDS", "4"), ("ECOFLOW_RECONNECT_MIN_SECONDS", "301"),
                            ("ECOFLOW_RECONNECT_MAX_SECONDS", "4"), ("ECOFLOW_AUTH_RETRY_SECONDS", "29"),
                            ("ECOFLOW_MQTT_CREDENTIAL_TTL_SECONDS", "-1"),
                            ("ECOFLOW_MQTT_CREDENTIAL_TTL_SECONDS", "604801"),
                            ("ECOFLOW_MQTT_CREDENTIAL_TTL_SECONDS", "unknown"),
                            ("LOG_LEVEL", "INVALID_LOG_LEVEL")):
            for loader in (Config, ServerConfig):
                with self.subTest(key=name, value=value, loader=loader.__name__), self.assertRaises(ConfigError):
                    loader.from_env({**self.env, name: value})

    def test_explicit_alias_never_echoes_credentials(self):
        for alias in ("ups-138 0000 0000", "ups-R655 test1234", "ups-" + self.params["password"] + "test"):
            with self.assertRaises(ConfigError) as error:
                Config.from_probe({**self.params, "device_name": alias}, ServerConfig())
            self.assertNotIn(alias, str(error.exception))


if __name__ == "__main__":
    unittest.main()
