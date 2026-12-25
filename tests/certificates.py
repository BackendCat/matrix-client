"""TLS for the tests: authorities that exist only here, good and false certificates by them, a TLS end in front of a server, and a wire that
breaks what passes. Every key is made for one run and lies in its temporary folder."""

import contextlib
import os
import re
import socket
import ssl
import subprocess
import tempfile
import threading

AUTHORITY = "basicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\n"
KINDS = {
    "P-256": ["-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256"],
    "P-384": ["-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-384"],
    "RSA": ["-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"],
}


def server_extensions(names="DNS:localhost", usage="serverAuth", more=""):
    return f"basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage={usage}\nsubjectAltName={names}\n{more}"


class Certificates:
    """A folder with certificates. `trusted` is the file with the only authorities that the program shall believe."""

    def __init__(self):
        self.folder = tempfile.mkdtemp(prefix="certificates-", dir=os.environ.get("TMPDIR"))
        self.make("root", None, AUTHORITY)
        self.make("rsa_root", None, AUTHORITY, kind="RSA")
        self.trusted = self.joined("trusted", ["root", "rsa_root"])

    def path(self, name):
        return os.path.join(self.folder, name)

    def make(self, name, issuer, extensions, kind="P-256", subject=None, since="20260101000000Z", until="20360101000000Z"):
        self._openssl("genpkey", *KINDS[kind], "-out", self.path(f"{name}.key"))
        self._openssl("req", "-new", "-key", self.path(f"{name}.key"), "-subj", f"/CN={subject or name}", "-out", self.path(f"{name}.csr"))
        with open(self.path(f"{name}.ext"), "w") as file:
            file.write(extensions)
        signer = ["-CA", self.path(f"{issuer}.crt"), "-CAkey", self.path(f"{issuer}.key")] if issuer else ["-signkey", self.path(f"{name}.key")]
        self._openssl("x509", "-req", "-in", self.path(f"{name}.csr"), *signer, "-sha256", "-extfile", self.path(f"{name}.ext"),
                      "-not_before", since, "-not_after", until, "-out", self.path(f"{name}.crt"))

    def joined(self, name, parts):
        with open(self.path(f"{name}.pem"), "w") as file:
            for part in parts:
                with open(self.path(f"{part}.crt")) as certificate:
                    file.write(certificate.read())
        return self.path(f"{name}.pem")

    def _openssl(self, *arguments):
        subprocess.run(["openssl", *arguments], check=True, capture_output=True)


class TlsEnd:
    """Speaks TLS with the program, and plainly with the server at `port` behind it."""

    def __init__(self, chain, key, port, newest=ssl.TLSVersion.TLSv1_3):
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.maximum_version = newest
        self.context.load_cert_chain(chain, key)
        self.behind = port
        self.received = b""
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.address = f"https://localhost:{self.port}"
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            connection, _ = self.listener.accept()
            threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, connection):
        try:
            with self.context.wrap_socket(connection, server_side=True) as program, socket.create_connection(("127.0.0.1", self.behind)) as server:
                server.sendall(self._request(program))
                while passed := server.recv(65536):
                    program.sendall(passed)
                program.unwrap()
        except OSError:
            pass

    def _request(self, program):
        """The one request of a connection, whole: one thread must not write TLS while another one reads it."""
        request = b""
        while passed := program.recv(65536):
            request += passed
            self.received += passed
            head, end, body = request.partition(b"\r\n\r\n")
            if end and len(body) >= int(re.search(rb"(?i)content-length: (\d+)", head)[1]):
                break
        return request


class BadWire:
    """Carries bytes to `port` and back. `harm(at, passed)` gets what the server sends and gives what arrives, or `None` for a cut."""

    def __init__(self, port, harm):
        self.harm = harm
        self.behind = port
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.address = f"https://localhost:{self.listener.getsockname()[1]}"
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            connection, _ = self.listener.accept()
            threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, program):
        with program, socket.create_connection(("127.0.0.1", self.behind)) as server:
            threading.Thread(target=self._pass, args=(program, server), daemon=True).start()
            at = 0
            try:
                while passed := server.recv(65536):
                    arrives = self.harm(at, passed)
                    if arrives is None:
                        return
                    program.sendall(arrives)
                    at += len(passed)
            except OSError:
                pass
            finally:
                # The other thread still reads, and `close` alone would wait for it.
                with contextlib.suppress(OSError):
                    program.shutdown(socket.SHUT_RDWR)

    def _pass(self, program, server):
        try:
            while passed := program.recv(65536):
                server.sendall(passed)
        except OSError:
            pass
