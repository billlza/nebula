from __future__ import annotations

import sys
import unittest
from email.message import Message
from pathlib import Path
from urllib import error, request


REGISTRY_DIR = Path(__file__).resolve().parents[2] / "tooling" / "registry"
sys.path.insert(0, str(REGISTRY_DIR))

from registry_contract import (
    PackageIdentity,
    RegistryContractError,
    RegistryEndpoint,
    RegistryRedirectHandler,
    authorization_matches,
    decode_route_identity,
    validate_token,
)


class PackageIdentityTests(unittest.TestCase):
    def test_portable_identity_accepts_current_contract(self) -> None:
        identity = PackageIdentity("nebula_pkg-1", "1.2.3-alpha.1+build_7")
        self.assertEqual(identity.source_hint, "nebula_pkg-1@1.2.3-alpha.1+build_7")

    def test_unsafe_identity_components_are_rejected(self) -> None:
        for name in ("", "std", "../pkg", "pkg/name", "Pkg", "con", "包"):
            with self.subTest(name=name), self.assertRaises(RegistryContractError):
                PackageIdentity(name, "1.0.0")
        for version in (
            "",
            ".",
            "..",
            "1.",
            "../1",
            "1/2",
            "1.0.0-RC1",
            "CON",
            "版本",
        ):
            with self.subTest(version=version), self.assertRaises(RegistryContractError):
                PackageIdentity("pkg", version)

    def test_version_grammar_is_injective_on_case_insensitive_filesystems(self) -> None:
        self.assertEqual(PackageIdentity("pkg", "1.0.0-rc1").version, "1.0.0-rc1")
        with self.assertRaises(RegistryContractError):
            PackageIdentity("pkg", "1.0.0-RC1")

    def test_route_components_are_decoded_exactly_once(self) -> None:
        identity = decode_route_identity("pkg", "1.0.0%2Bbuild")
        self.assertEqual(identity.version, "1.0.0+build")
        for encoded in ("%2E%2E", "%252F", "%2F"):
            with self.subTest(encoded=encoded), self.assertRaises(RegistryContractError):
                decode_route_identity(encoded, "1.0.0")

    def test_bearer_token_contract_is_visible_ascii(self) -> None:
        token = "header.payload_signature-1"
        self.assertEqual(validate_token(token), token)
        for invalid in ("has space", "line\nbreak", "令牌"):
            with self.subTest(token=invalid), self.assertRaises(RegistryContractError):
                validate_token(invalid)

        headers = Message()
        headers.add_header("Authorization", "Bearer s\N{LATIN SMALL LETTER E WITH ACUTE}cret")
        self.assertFalse(authorization_matches(headers, "secret"))


class RegistryUrlTests(unittest.TestCase):
    def test_registry_url_requires_http_without_userinfo(self) -> None:
        endpoint = RegistryEndpoint.parse("https://registry.example/base/")
        self.assertEqual(endpoint.base_url, "https://registry.example/base")
        for url in (
            "file:///tmp/registry",
            "https://user:secret@registry.example",
            "https://registry.example/base?q=1",
            "http://registry.example/base",
            "registry.example",
        ):
            with self.subTest(url=url), self.assertRaises(RegistryContractError):
                RegistryEndpoint.parse(url)

    def test_cross_origin_redirect_strips_authorization(self) -> None:
        handler = RegistryRedirectHandler()
        original = request.Request(
            "https://registry.example/v1/packages/pkg/1/archive",
            headers={"Authorization": "Bearer secret"},
        )
        redirected = handler.redirect_request(
            original,
            None,
            302,
            "Found",
            {},
            "https://objects.example/package.tar.gz",
        )
        self.assertIsNotNone(redirected)
        self.assertIsNone(redirected.get_header("Authorization"))

    def test_same_origin_redirect_retains_authorization(self) -> None:
        handler = RegistryRedirectHandler()
        original = request.Request(
            "https://registry.example/v1/package",
            headers={"Authorization": "Bearer secret"},
        )
        redirected = handler.redirect_request(
            original,
            None,
            302,
            "Found",
            {},
            "https://registry.example/v1/package-2",
        )
        self.assertEqual(redirected.get_header("Authorization"), "Bearer secret")

    def test_redirect_rejects_https_downgrade_without_relying_on_a_token(self) -> None:
        handler = RegistryRedirectHandler()
        original = request.Request(
            "https://registry.example/v1/package",
            headers={"Authorization": "Bearer secret"},
        )
        with self.assertRaises(error.HTTPError) as raised:
            handler.redirect_request(
                original,
                None,
                302,
                "Found",
                {},
                "http://registry.example/v1/package",
            )
        raised.exception.close()

    def test_redirect_cannot_cross_the_loopback_trust_boundary(self) -> None:
        handler = RegistryRedirectHandler()
        original = request.Request("https://registry.example/v1/package")
        with self.assertRaises(error.HTTPError) as raised:
            handler.redirect_request(
                original,
                None,
                302,
                "Found",
                {},
                "https://127.0.0.1:8443/internal",
            )
        raised.exception.close()

        original = request.Request("https://127.0.0.1:8443/v1/package")
        with self.assertRaises(error.HTTPError) as raised:
            handler.redirect_request(
                original,
                None,
                302,
                "Found",
                {},
                "https://registry.example/internal",
            )
        raised.exception.close()


if __name__ == "__main__":
    unittest.main()
