"""Local HTTP/HTTPS checks for the Basic Auth scrape contract. No EcoFlow login."""
import base64
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
import http.client
import io
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from exporter import ConfigError, ServerConfig, SessionPool, healthcheck, http_server


requires_openssl = unittest.skipUnless(shutil.which("openssl"), "requires openssl for local TLS tests")


def generate_tls(directory, *args, check=True):
    script = Path(__file__).resolve().parents[1] / "scripts" / "generate_tls.py"
    env = os.environ.copy()
    env.pop("EXPORTER_TLS_SERVER_NAME", None)
    return subprocess.run([sys.executable, "-B", script, *args], cwd=directory, check=check,
                          env=env, capture_output=True, timeout=30)


class ScrapeTransportTests(unittest.TestCase):
    def serve(self, settings):
        pool = SessionPool(settings)
        server = http_server(pool, "127.0.0.1", 0)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(pool.stop)
        self.addCleanup(thread.join, timeout=2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return pool, server, replace(settings, port=server.server_port)

    def check_basic(self, pool, conn):
        user, sn = "13800000000", "R655TEST1234"
        password = " TEST:測試|+secret "
        token = base64.b64encode(f"{user}:{password}".encode()).decode()
        headers = {"Authorization": "Basic " + token}
        with patch.object(pool, "snapshot", return_value={"device": "home-ups", "probe_success": False}) as snap:
            conn.request("GET", f"/probe?sn={sn}&device_name=home-ups", headers=headers)
            response = conn.getresponse()
            body = response.read()
            self.assertEqual(response.status, 200)
            self.assertIn(b'probe_success{device="home-ups"} 0.0', body)
            config = snap.call_args.args[0]
            self.assertEqual((config.account, config.sn, config.password), (user, sn, password))
            for secret in (user, sn, password, token):
                self.assertNotIn(secret.encode(), body + response.headers.as_bytes())

    def test_http_never_infers_transport_from_the_client_network(self):
        pool, server, settings = self.serve(ServerConfig.from_env({}))
        self.assertEqual(healthcheck(settings), 0)
        # Simulate LAN, VPN and other peers over real loopback sockets.
        finish = server.finish_request
        for peer in ("10.11.12.13", "100.99.88.77", "192.0.2.2"):
            with self.subTest(peer=peer), patch.object(server, "finish_request",
                    side_effect=lambda sock, addr: finish(sock, (peer, addr[1]))):
                client = http.client.HTTPConnection("127.0.0.1", settings.port, timeout=2)
                self.addCleanup(client.close)
                self.check_basic(pool, client)

    def test_bad_or_incomplete_tls_settings_do_not_fall_back_to_http(self):
        cert, key = "EXPORTER_TLS_CERT_FILE", "EXPORTER_TLS_KEY_FILE"
        for field in [cert, key]:
            with self.assertRaises(ConfigError):
                ServerConfig.from_env({field: "missing"})
        settings = ServerConfig.from_env({cert: "missing", key: "missing"})
        with self.assertRaises(ConfigError):
            http_server(SessionPool(settings), "127.0.0.1", 0)

    @requires_openssl
    def test_default_https_health_trust_and_hostname_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            generate_tls(directory)
            output = Path(directory) / "secrets" / "exporter-tls"
            cert, key = output / "tls.crt", output / "tls.key"
            self.assertEqual(key.stat().st_mode & 0o777, 0o600)
            _, _, settings = self.serve(ServerConfig(tls_cert_file=str(cert), tls_key_file=str(key)))
            with socket.create_connection(("127.0.0.1", settings.port), timeout=2):
                # An incomplete handshake must not block the next scrape.
                with patch.dict(os.environ, {"EXPORTER_TLS_SERVER_NAME": "ecoflow-exporter"}):
                    self.assertEqual(healthcheck(settings), 0)
                with patch.dict(os.environ, {"EXPORTER_TLS_SERVER_NAME": "wrong.invalid"}):
                    with self.assertRaises(ssl.SSLCertVerificationError):
                        healthcheck(settings)
                with socket.create_connection(("127.0.0.1", settings.port), timeout=2) as sock:
                    untrusted = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                    with self.assertRaises(ssl.SSLCertVerificationError):
                        untrusted.wrap_socket(sock, server_hostname="ecoflow-exporter")
                with socket.create_connection(("127.0.0.1", settings.port), timeout=2) as sock:
                    trusted = ssl.create_default_context(cafile=cert)
                    with trusted.wrap_socket(sock, server_hostname="ecoflow-exporter") as conn:
                        self.assertEqual(conn.getpeercert()["subjectAltName"], (("DNS", "ecoflow-exporter"),))
                        conn.sendall(b"GET /healthz HTTP/1.0\r\n\r\n")
                        with http.client.HTTPResponse(conn) as response:
                            response.begin()
                            self.assertEqual(response.read(), b"ok\n")

    @requires_openssl
    def test_verified_https_basic_auth_with_ip_certificate_in_empty_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            generate_tls(directory, "--output-dir", directory, "--server-name", "127.0.0.1")
            cert, key = Path(directory) / "tls.crt", Path(directory) / "tls.key"
            pool, _, settings = self.serve(ServerConfig(tls_cert_file=str(cert), tls_key_file=str(key)))
            with patch.dict(os.environ, {"EXPORTER_TLS_SERVER_NAME": "127.0.0.1"}):
                self.assertEqual(healthcheck(settings), 0)
            client = http.client.HTTPSConnection("127.0.0.1", settings.port, timeout=2,
                                                  context=ssl.create_default_context(cafile=cert))
            self.addCleanup(client.close)
            self.check_basic(pool, client)

    @requires_openssl
    def test_exporter_generate_tls_only_creates_pair_and_cli_overrides_environment(self):
        script = Path(__file__).resolve().parents[1] / "exporter.py"
        # Generation must not start a listener or validate unrelated exporter settings.
        env = dict(os.environ, EXPORTER_TLS_SERVER_NAME="env.invalid", EXPORTER_PORT="invalid")
        with tempfile.TemporaryDirectory() as directory:
            for name, args in (("env.invalid", []), ("cli.invalid", ["--server-name", "cli.invalid"])):
                with self.subTest(name=name):
                    out = Path(directory) / name
                    cmd = [sys.executable, "-B", script, "--generate-tls", "--output-dir", out, *args]
                    result = subprocess.run(cmd, cwd=directory, env=env, capture_output=True, timeout=15, check=True)
                    self.assertNotIn(b"PRIVATE KEY", result.stdout + result.stderr)
                    self.assertEqual({p.name for p in out.iterdir()}, {"tls.crt", "tls.key"})
                    cert, key = out / "tls.crt", out / "tls.key"
                    _, _, settings = self.serve(ServerConfig(tls_cert_file=str(cert), tls_key_file=str(key)))
                    with patch.dict(os.environ, {"EXPORTER_TLS_SERVER_NAME": name}):
                        self.assertEqual(healthcheck(settings), 0)
                    previous = cert.read_bytes(), key.read_bytes()
                    again = subprocess.run(cmd, cwd=directory, env=env, capture_output=True, timeout=15)
                    self.assertNotEqual(again.returncode, 0)
                    self.assertTrue(previous == (cert.read_bytes(), key.read_bytes()))
            self.assertEqual({p.name for p in Path(directory).iterdir()}, {"env.invalid", "cli.invalid"})

    @requires_openssl
    def test_only_root_container_changes_owner_of_unpublished_key(self):
        from scripts.generate_tls import generate

        for container, uid in ((True, 0), (True, 10001), (False, 0)):
            with self.subTest(container=container, uid=uid), tempfile.TemporaryDirectory() as directory:
                out = Path(directory)

                def check_private_key(path, owner, group):
                    self.assertEqual((owner, group), (10001, 10001))
                    self.assertEqual(path.parent.parent, out)
                    self.assertEqual(path.name, "tls.key")
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    self.assertFalse((out / "tls.key").exists())
                    self.assertFalse((out / "tls.crt").exists())

                with (patch("os.geteuid", return_value=uid),
                      patch("os.chown", side_effect=check_private_key) as chown,
                      redirect_stdout(io.StringIO())):
                    generate(out, "DNS:ecoflow-exporter", container=container)
                    self.assertEqual(chown.call_count, int(container and uid == 0))

    @requires_openssl
    def test_generator_refuses_to_replace_pair_partial_files_or_dangling_links(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "pair"
            generate_tls(directory, "--output-dir", out)
            original = {path: path.read_bytes() for path in out.iterdir()}
            self.assertNotEqual(generate_tls(directory, "--output-dir", out, check=False).returncode, 0)
            self.assertTrue(all(path.read_bytes() == data for path, data in original.items()))
            for name in ("tls.key", "tls.crt"):
                for link in (False, True):
                    with self.subTest(name=name, link=link), tempfile.TemporaryDirectory(dir=directory) as dest:
                        path = Path(dest) / name
                        if link:
                            path.symlink_to("nonexistent")
                        else:
                            path.write_bytes(b"existing")
                        self.assertNotEqual(generate_tls(directory, "--output-dir", dest, check=False).returncode, 0)
                        self.assertEqual(list(Path(dest).iterdir()), [path])
                        if link:
                            self.assertEqual(os.readlink(path), "nonexistent")
                        else:
                            self.assertEqual(path.read_bytes(), b"existing")

    @requires_openssl
    def test_generator_rejects_invalid_server_names_before_creating_files(self):
        with tempfile.TemporaryDirectory() as directory:
            for name in ("https://host", "host:9098", "bad,DNS:other", "host\nCA=TRUE", "999.0.0.1"):
                with self.subTest(name=name):
                    result = generate_tls(directory, "--server-name", name, check=False)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(list(Path(directory).iterdir()), [])

    @requires_openssl
    def test_healthcheck_rejects_matching_common_name_without_san(self):
        with tempfile.TemporaryDirectory() as directory:
            cert = str(Path(directory) / "tls.crt")
            key = str(Path(directory) / "tls.key")
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                            "-subj", "/CN=ecoflow-exporter", "-keyout", key, "-out", cert],
                           check=True, capture_output=True, timeout=30)
            _, _, settings = self.serve(ServerConfig(tls_cert_file=cert, tls_key_file=key))
            with patch.dict(os.environ, {"EXPORTER_TLS_SERVER_NAME": "ecoflow-exporter"}):
                with self.assertRaises(ssl.SSLCertVerificationError):
                    healthcheck(settings)

    def test_failures_do_not_log_or_reflect_basic_credentials_or_query_sn(self):
        pool, _, settings = self.serve(ServerConfig())
        user, sn = "13800000000", "R655TEST1234"
        token = base64.b64encode(f"{user}:FAKE_PASSWORD".encode()).decode()
        client = http.client.HTTPConnection("127.0.0.1", settings.port, timeout=2)
        self.addCleanup(client.close)
        failure = RuntimeError(f"{user} {sn} FAKE_PASSWORD {token}")
        with (
            patch.object(pool, "snapshot", side_effect=failure),
            self.assertLogs("ecoflow_exporter") as logs,
            redirect_stderr(io.StringIO()) as access_log,
        ):
            client.request("GET", f"/probe?sn={sn}", headers={"Authorization": "Basic " + token})
            response = client.getresponse()
            self.assertEqual(response.status, 503)
            output = response.read() + response.headers.as_bytes() + str(logs.output).encode()
            output += access_log.getvalue().encode()
        for secret in (user, sn, "FAKE_PASSWORD", token):
            self.assertNotIn(secret.encode(), output)
