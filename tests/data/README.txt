Test data. Nothing here is secret or used outside the tests.

test-only-localhost-*.pem and test-only-othername-*.pem: self-signed TLS certificates and
their private keys for the local server in tests/test_updates.py (ADR-0028). They are valid
for 100 years, so the tests never fail with "certificate expired". The keys protect nothing:
do not trust these certificates anywhere.

Made with the openssl that comes with Git for Windows (OpenSSL 3.2):
  openssl req -x509 -newkey rsa:2048 -nodes -days 36500 -sha256 -keyout KEY -out CERT \
    -subj "/CN=<name> (Anticline TEST ONLY)" -addext "subjectAltName=<names>" \
    -addext "basicConstraints=critical,CA:TRUE" \
    -addext "keyUsage=critical,digitalSignature,keyCertSign" -addext "extendedKeyUsage=serverAuth"
localhost: names DNS:localhost,IP:127.0.0.1.  othername: DNS:other.invalid (wrong-host test).
