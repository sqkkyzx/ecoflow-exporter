"""Offline checks for the native HTTP acceptance test."""
from contextlib import redirect_stdout
import base64
import io
import json
import os
from pathlib import Path
import ssl
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import urllib.parse

from exporter import Config
from ecoflow_exporter.metrics import render_metrics
from validation import live_smoke


class LiveSmokeTests(unittest.TestCase):
    def setUp(self):
        self.config = Config("13800000000", ' FAKE 測試:secret"+ ', "R655TEST1234")
        self.credentials = f"{self.config.account}:{self.config.password}"
        self.encoded = base64.b64encode(self.credentials.encode("utf-8")).decode("ascii")
        self.state = {
            "device": "river3", "now": 1020, "connected": True, "subscribed": True,
            "login_ok": True, "probe_success": True,
            "values": {"cms_batt_soc": {"timestamp": 1000, "value": 0},
                       "plug_in_info_ac_charger_flag": {"timestamp": 1000, "value": 0}},
            "counters": {"login_attempts": 1, "decoded_live": 8, "reads_stale": 1},
        }

    def check_responses(self, bodies, *, check_recovery=False):
        responses = []
        for body in bodies:
            response = MagicMock(status=200)
            response.read.return_value = body
            response.__enter__.return_value = response
            responses.append(response)
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()) as output, \
                patch.object(live_smoke.urllib.request, "build_opener") as opener, \
                patch.object(live_smoke, "time") as clock:
            clock.monotonic.side_effect = [0, *range(len(bodies)), len(bodies), len(bodies)]
            opener.return_value.open.side_effect = responses
            code = live_smoke.check_probes(self.config, Path(directory), duration=len(bodies), interval=1,
                                           check_recovery=check_recovery)
            self.requests = opener.return_value.open.call_args_list
            self.handlers = opener.call_args.args
            result = (Path(directory) / "summary.json").read_text()
            metrics = Path(directory) / "metrics.prom"
            for secret in (self.config.account, self.config.password, self.config.sn, self.encoded):
                self.assertNotIn(secret, result + output.getvalue())
            return code, json.loads(result), metrics.read_bytes() if metrics.exists() else None

    def test_sn_and_alias_in_loopback_url_with_utf8_basic_and_redirects_blocked(self):
        self.check_responses([render_metrics(self.state)] * 2)
        self.assertEqual(len(self.requests), 2)
        for call in self.requests:
            request = call.args[0]
            endpoint, _, query = request.full_url.partition("?")
            self.assertEqual(endpoint, "http://127.0.0.1:9098/probe")
            self.assertEqual(urllib.parse.parse_qs(query, keep_blank_values=True),
                             {"sn": [self.config.sn], "device_name": [self.config.device_name]})
            self.assertEqual(request.get_header("Authorization"), "Basic " + self.encoded)
            self.assertNotIn("Authorization", request.headers)
        proxy = next(h for h in self.handlers if isinstance(h, urllib.request.ProxyHandler))
        self.assertEqual(proxy.proxies, {})
        handler = next(h for h in self.handlers if isinstance(h, urllib.request.HTTPRedirectHandler))
        self.assertIsNone(handler.redirect_request(request, None, 302, "", {}, "https://example.invalid/"))

    def test_accepts_warming_up_then_valid_zero_readings(self):
        final = render_metrics(self.state)
        code, summary, saved = self.check_responses([render_metrics({"probe_success": False}), final])
        self.assertEqual(code, 0)
        self.assertTrue(summary["probe_live_passed"])
        self.assertEqual(summary["http_scrapes"], 2)
        self.assertEqual(summary["counters"]["reads_stale"], 1)
        self.assertEqual(saved, final)

    def test_http_200_without_data_or_with_repeated_login_fails(self):
        self.state["counters"]["login_attempts"] = 2
        for body in (render_metrics({"probe_success": False}), render_metrics(self.state)):
            code, summary, _ = self.check_responses([body])
            self.assertEqual(code, 1)
            self.assertFalse(summary["probe_live_passed"])

    def test_recovery_requires_fresh_stale_fresh_and_a_new_stale_request(self):
        before = render_metrics(self.state)
        self.state["values"]["cms_batt_soc"]["timestamp"] = 1121
        self.state.update(now=1121, probe_success=False)
        stale = render_metrics(self.state)
        self.state["values"]["plug_in_info_ac_charger_flag"]["timestamp"] = 1121
        self.state.update(probe_success=True)
        unchanged = render_metrics(self.state)
        self.state["counters"]["reads_stale"] += 1
        after = render_metrics(self.state)
        self.state["counters"]["read_errors"] = 1
        failed_enqueue = render_metrics(self.state)
        for responses in ([before, after], [stale, after], [before, stale, unchanged, after],
                          [before, stale, failed_enqueue]):
            code, summary, _ = self.check_responses(responses, check_recovery=True)
            self.assertEqual(code, 1)
            self.assertFalse(summary["recovery_observed"])
        code, summary, _ = self.check_responses([before, stale, after], check_recovery=True)
        self.assertEqual(code, 0)
        self.assertEqual(summary["stale_observed"], ["ac_connected"])
        self.assertEqual(summary["ready_scrapes"], 2)
        self.assertTrue(summary["recovery_observed"])

    def test_inconsistent_or_missing_http_series_are_rejected(self):
        body = render_metrics(self.state)
        for prefix in (b"ecoflow_battery_soc_percent{", b"ecoflow_ac_connected{", b"probe_success{",
                       b"ecoflow_metric_available{", b"ecoflow_login_attempts_total{"):
            with self.subTest(prefix=prefix), self.assertRaises(live_smoke.SmokeError):
                live_smoke.parse_scrape(b"".join(line for line in body.splitlines(True)
                                                 if not line.startswith(prefix)), self.config)
        for field, bad in (("cms_batt_soc", 120), ("plug_in_info_ac_charger_flag", 2)):
            metric = "battery_soc_percent" if field == "cms_batt_soc" else "ac_connected"
            name = f'ecoflow_{metric}{{device="river3"}} '.encode()
            with self.assertRaises(live_smoke.SmokeError):
                live_smoke.parse_scrape(body.replace(name + b"0.0", name + str(bad).encode()), self.config)

    def test_leaks_abort_before_metrics_or_exception_text_can_be_saved(self):
        for secret in (self.config.sn, self.config.account, self.config.password,
                       urllib.parse.quote_plus(self.config.password), self.encoded, "Basic " + self.encoded):
            code, summary, saved = self.check_responses([render_metrics(self.state) + b"# " + secret.encode()])
            self.assertEqual(code, 1)
            self.assertTrue(summary["credentials_in_metrics"])
            self.assertIsNone(saved)


class TrustTests(unittest.TestCase):
    @patch.object(live_smoke.sys, "platform", "darwin")
    @patch.dict(os.environ, {"SSL_CERT_FILE": "operator.pem"})
    @patch.object(ssl, "create_default_context")
    def test_explicit_ca_is_respected(self, context):
        live_smoke.configure_ca()
        context.assert_called_once_with(cafile="operator.pem")
        self.assertEqual(os.environ["SSL_CERT_FILE"], "operator.pem")

    @patch.object(live_smoke.sys, "platform", "darwin")
    @patch.dict(os.environ, clear=True)
    @patch.object(live_smoke.subprocess, "check_output", return_value=b"synthetic roots")
    def test_generated_bundle_must_validate_and_is_reused(self, export):
        with tempfile.TemporaryDirectory() as directory, patch.object(live_smoke, "ROOT", Path(directory)):
            with self.assertRaises(ssl.SSLError):
                live_smoke.configure_ca()
            self.assertNotIn("SSL_CERT_FILE", os.environ)
            self.assertFalse(list(Path(directory).rglob("*.pem")))
            export.reset_mock()
            with patch.object(ssl, "create_default_context"):
                live_smoke.configure_ca()
                path = os.environ.pop("SSL_CERT_FILE")
                self.assertEqual(Path(path).read_bytes(), b"synthetic roots")
                live_smoke.configure_ca()
                self.assertEqual(os.environ["SSL_CERT_FILE"], path)
            export.assert_called_once()
