"""Create an opt-in, self-signed server certificate for compose.https.yaml."""
import argparse
import ipaddress
import os
from pathlib import Path
import re
import subprocess
import tempfile


def subject_alt_name(name):
    """Allow one literal IP or ASCII DNS name, never OpenSSL configuration syntax."""
    if "%" not in name:
        try:
            return f"IP:{ipaddress.ip_address(name)}"
        except ValueError:
            pass
    label = r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    if (len(name) > 253 or re.fullmatch(r"[0-9.]+", name)
            or not all(re.fullmatch(label, part) for part in name.split("."))):
        raise argparse.ArgumentTypeError("請指定單一 DNS 名稱或 IP，不含協議、埠或路徑。")
    return f"DNS:{name}"


def generate(directory, san, *, container=False):
    if directory.is_symlink():
        raise ValueError("輸出目錄不可為符號連結。")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    cert, key = directory / "tls.crt", directory / "tls.key"
    if any(os.path.lexists(p) for p in (cert, key)):
        raise FileExistsError
    with tempfile.TemporaryDirectory(dir=directory) as scratch:
        work = Path(scratch)
        config = work / "openssl.cnf"
        config.write_text(f"""[req]
prompt = no
distinguished_name = subject
x509_extensions = server
[subject]
O = EcoFlow Exporter
[server]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature,keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = {san}
""", encoding="ascii")
        tmp_cert, tmp_key = work / cert.name, work / key.name
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                        "-sha256", "-days", "365", "-config", str(config),
                        "-out", str(tmp_cert), "-keyout", str(tmp_key)],
                       check=True, capture_output=True)
        tmp_key.chmod(0o600)
        tmp_cert.chmod(0o644)
        details = subprocess.check_output(["openssl", "x509", "-in", str(tmp_cert),
                                           "-noout", "-sha256", "-fingerprint", "-enddate"], text=True)
        # One-off root container on a Docker-created bind mount. Keep the
        # directory untouched and give only the new private key to the runtime UID.
        if container and os.geteuid() == 0:
            os.chown(tmp_key, 10001, 10001)
        # Publish complete files without replacing a concurrently created key or certificate.
        os.link(tmp_key, key)
        try:
            os.link(tmp_cert, cert)
        except OSError:
            if key.samefile(tmp_key):
                key.unlink()
            raise
    print(f"已建立 {cert} 和 {key}（{san}）。僅將 tls.crt 提供給採集端。")
    print(details, end="")


def main(argv=None, *, container=False):
    destination = Path("/run/exporter-tls" if container else "secrets/exporter-tls")
    parser = argparse.ArgumentParser(prog="exporter.py --generate-tls" if container else None,
                                     description="為 exporter 建立有效期 365 天的自簽伺服器憑證。")
    parser.add_argument("--server-name", type=subject_alt_name,
                        default=os.environ.get("EXPORTER_TLS_SERVER_NAME", "ecoflow-exporter"),
                        help="憑證 SAN，預設讀取 EXPORTER_TLS_SERVER_NAME，未設定時為 ecoflow-exporter")
    parser.add_argument("--output-dir", type=Path, default=destination,
                        help="輸出目錄，預設為 %(default)s")
    args = parser.parse_args(argv)
    old_mask = os.umask(0o077)
    try:
        generate(args.output_dir, args.server_name, container=container)
    except FileExistsError:
        parser.error("輸出位置已存在檔案，拒絕覆寫。換證請用 --output-dir 指定新目錄。")
    except subprocess.CalledProcessError:
        parser.error("OpenSSL 無法建立或讀取憑證。請檢查 OpenSSL 版本與目錄權限。")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    finally:
        os.umask(old_mask)


if __name__ == "__main__":
    main()
