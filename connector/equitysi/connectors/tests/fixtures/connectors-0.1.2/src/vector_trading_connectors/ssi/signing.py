"""SSI FastConnect request signing: RSA PKCS#1 v1.5 over SHA-256, hex, over the exact body bytes.

SSI issues the private key as a base64-encoded XML ``RSAKeyValue`` document (its own sample client
decodes it the same way; see ``NOTES.md``). A signed call sends ``X-Signature`` with the lowercase
hex of ``PKCS1v15(SHA256(body))`` where ``body`` is the UTF-8 JSON the client actually puts on the
wire. ``encode_body`` is that encoder: it writes ``Decimal`` as an exact JSON number, so the bytes
signed are the bytes sent, with no float round trip.

Standard library only: the connector package depends on ``httpx`` alone.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Final
from xml.etree import ElementTree

from vector_trading.connectors.errors import ConnectorConfigError

__all__ = ["PrivateKey", "encode_body"]

#: DER prefix of the PKCS#1 v1.5 DigestInfo for SHA-256 (RFC 8017 section 9.2, note 1).
_SHA256_PREFIX: Final = bytes.fromhex("3031300d060960864801650304020105000420")
_MIN_BITS = 2048
_JSON_TYPES: Final = (str, bool, int, Decimal, list, tuple, dict)


def _key_error(detail: str) -> ConnectorConfigError:
    """A key-shape error that names the part but never echoes the key or a component."""
    return ConnectorConfigError(
        f"the private key is not usable: {detail}. Paste the base64 key file SSI issued "
        "(an XML RSAKeyValue document), not a PEM file.",
        field="private_key",
    )


def _component(root: ElementTree.Element, name: str) -> int:
    element = root.find(name)
    text = "" if element is None or element.text is None else element.text.strip()
    if not text:
        raise _key_error(f"the RSAKeyValue component {name} is missing")
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise _key_error(f"the RSAKeyValue component {name} is not base64") from None
    if not raw:
        raise _key_error(f"the RSAKeyValue component {name} is empty")
    return int.from_bytes(raw, "big")


@dataclass(frozen=True, repr=False)
class PrivateKey:
    """One RSA key pair parsed from SSI's XML key file; signs and self-verifies."""

    modulus: int
    exponent: int
    private_exponent: int
    prime_p: int
    prime_q: int

    @classmethod
    def from_ssi(cls, text: str) -> PrivateKey:
        """Parse the base64 XML ``RSAKeyValue`` SSI issues; the XML form is accepted too."""
        if not isinstance(text, str) or not text.strip():
            raise _key_error("the value is empty")
        stripped = "".join(text.split())
        if "<" in stripped:
            document = stripped
        else:
            try:
                document = base64.b64decode(stripped, validate=True).decode("utf-8")
            except (binascii.Error, UnicodeDecodeError, ValueError):
                raise _key_error("the value is neither base64 nor XML") from None
        try:
            root = ElementTree.fromstring(document)  # noqa: S314 - the caller's own key file
        except ElementTree.ParseError:
            raise _key_error("the decoded document is not XML") from None
        if root.tag != "RSAKeyValue":
            raise _key_error("the XML root is not RSAKeyValue")
        modulus = _component(root, "Modulus")
        exponent = _component(root, "Exponent")
        private_exponent = _component(root, "D")
        prime_p = _component(root, "P")
        prime_q = _component(root, "Q")
        if modulus.bit_length() < _MIN_BITS:
            raise _key_error(f"the modulus is shorter than {_MIN_BITS} bits")
        if exponent < 3 or exponent % 2 == 0:
            raise _key_error("the public exponent is not a valid odd exponent")
        if private_exponent <= 0 or prime_p <= 1 or prime_q <= 1:
            raise _key_error("the private components are not positive")
        if prime_p * prime_q != modulus:
            raise _key_error("P times Q does not equal the Modulus")
        return cls(
            modulus=modulus,
            exponent=exponent,
            private_exponent=private_exponent,
            prime_p=prime_p,
            prime_q=prime_q,
        )

    def __repr__(self) -> str:
        """Never show the private components, even in a traceback or a debugger."""
        return f"PrivateKey(bits={self.modulus.bit_length()}, components redacted)"

    @property
    def size_bytes(self) -> int:
        """The modulus length in bytes, the length of a signature."""
        return (self.modulus.bit_length() + 7) // 8

    def _encoded_message(self, payload: bytes) -> bytes:
        digest_info = _SHA256_PREFIX + hashlib.sha256(payload).digest()
        padding = self.size_bytes - len(digest_info) - 3
        if padding < 8:
            raise _key_error("the modulus is too short for a SHA-256 signature")
        return b"\x00\x01" + b"\xff" * padding + b"\x00" + digest_info

    def sign(self, payload: bytes) -> str:
        """The lowercase hex PKCS#1 v1.5 signature of ``payload``, as ``X-Signature`` wants it."""
        message = int.from_bytes(self._encoded_message(payload), "big")
        signature = pow(message, self.private_exponent, self.modulus)
        return signature.to_bytes(self.size_bytes, "big").hex()

    def verify(self, payload: bytes, signature_hex: str) -> bool:
        """Check a signature with the public half; used by ``doctor()`` as a key-pair probe."""
        try:
            signature = int(signature_hex, 16)
        except ValueError:
            return False
        if signature <= 0 or signature >= self.modulus:
            return False
        recovered = pow(signature, self.exponent, self.modulus).to_bytes(self.size_bytes, "big")
        return recovered == self._encoded_message(payload)


def _encode(value: Any) -> str:
    """JSON with the spacing of the reference client and ``Decimal`` written as a number."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise TypeError("a non-finite Decimal cannot be a JSON body value")
        return format(value, "f")
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=True)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_encode(item) for item in value) + "]"
    if isinstance(value, Mapping):
        pairs = []
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("a JSON body key must be a string")
            pairs.append(json.dumps(key) + ": " + _encode(item))
        return "{" + ", ".join(pairs) + "}"
    raise TypeError(
        f"a JSON body cannot hold {type(value).__name__}; the body types are {_JSON_TYPES}"
    )


def encode_body(payload: Mapping[str, Any]) -> bytes:
    """The exact UTF-8 JSON body to sign and send for ``payload``."""
    return _encode(payload).encode("utf-8")
