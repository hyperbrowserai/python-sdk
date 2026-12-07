import asyncio
import inspect
import json
import logging
import os
import ssl
import sys
import threading
import weakref
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
    Union,
)
from typing_extensions import TypedDict

import certifi
import httpx
from cryptography import x509

TLS_LOGGER_NAME = "hyperbrowser.tls"
TLS_LOGGER = logging.getLogger(TLS_LOGGER_NAME)
if not logging.getLogger("hyperbrowser").handlers:
    logging.getLogger("hyperbrowser").addHandler(logging.NullHandler())

TLS_POLICY_ENV_VAR = "HYPERBROWSER_TLS_POLICY"
LOG_TLS_ENV_VAR = "HYPERBROWSER_LOG_TLS"

CLOUDFLARE_TLS12_CIPHERS: Tuple[str, ...] = (
    "ECDHE-ECDSA-AES128-GCM-SHA256",
    "ECDHE-RSA-AES128-GCM-SHA256",
    "ECDHE-ECDSA-AES256-GCM-SHA384",
    "ECDHE-RSA-AES256-GCM-SHA384",
    "ECDHE-ECDSA-CHACHA20-POLY1305",
    "ECDHE-RSA-CHACHA20-POLY1305",
)

TLS13_CIPHER_SUITES: Tuple[str, ...] = (
    "TLS_AES_128_GCM_SHA256",
    "TLS_AES_256_GCM_SHA384",
    "TLS_CHACHA20_POLY1305_SHA256",
)

DEFAULT_TLS13_GROUPS_PQC: Tuple[str, ...] = (
    "X25519MLKEM768",
    "X25519",
    "P-256",
    "P-384",
)

DEFAULT_CLASSICAL_GROUPS: Tuple[str, ...] = (
    "X25519",
    "P-256",
    "P-384",
)

DEFAULT_TLS_POLICY: Dict[str, str] = {
    "v1.2": "*",
    "v1.3": "*",
}

# Mapping of accepted group aliases (lowercased) ->
# (canonical_name, openssl_group_name, set_ecdh_curve_name, is_pqc)
_KNOWN_GROUPS: Dict[str, Tuple[str, str, str, bool]] = {
    "x25519mlkem768": ("X25519MLKEM768", "X25519MLKEM768", "X25519MLKEM768", True),
    "secp256r1mlkem768": (
        "SecP256r1MLKEM768",
        "SecP256r1MLKEM768",
        "SecP256r1MLKEM768",
        True,
    ),
    "secp384r1mlkem1024": (
        "SecP384r1MLKEM1024",
        "SecP384r1MLKEM1024",
        "SecP384r1MLKEM1024",
        True,
    ),
    "x25519": ("X25519", "X25519", "X25519", False),
    "p-256": ("P-256", "P-256", "prime256v1", False),
    "prime256v1": ("P-256", "P-256", "prime256v1", False),
    "secp256r1": ("P-256", "P-256", "prime256v1", False),
    "p-384": ("P-384", "P-384", "secp384r1", False),
    "secp384r1": ("P-384", "P-384", "secp384r1", False),
    "p-521": ("P-521", "P-521", "secp521r1", False),
    "secp521r1": ("P-521", "P-521", "secp521r1", False),
    "x448": ("X448", "X448", "X448", False),
}

# Standard IANA TLS 1.2 cipher names -> OpenSSL cipher names
_IANA_TO_OPENSSL_TLS12_CIPHERS: Dict[str, str] = {
    "TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256": "ECDHE-ECDSA-AES128-GCM-SHA256",
    "TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256": "ECDHE-RSA-AES128-GCM-SHA256",
    "TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384": "ECDHE-ECDSA-AES256-GCM-SHA384",
    "TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384": "ECDHE-RSA-AES256-GCM-SHA384",
    "TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256": "ECDHE-ECDSA-CHACHA20-POLY1305",
    "TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256": "ECDHE-RSA-CHACHA20-POLY1305",
    "TLS_ECDHE_ECDSA_WITH_AES_128_CBC_SHA256": "ECDHE-ECDSA-AES128-SHA256",
    "TLS_ECDHE_RSA_WITH_AES_128_CBC_SHA256": "ECDHE-RSA-AES128-SHA256",
    "TLS_ECDHE_ECDSA_WITH_AES_256_CBC_SHA384": "ECDHE-ECDSA-AES256-SHA384",
    "TLS_ECDHE_RSA_WITH_AES_256_CBC_SHA384": "ECDHE-RSA-AES256-SHA384",
}

_VERSION_ALIASES: Dict[str, str] = {
    "v1.2": "v1.2",
    "1.2": "v1.2",
    "tlsv1.2": "v1.2",
    "v1.3": "v1.3",
    "1.3": "v1.3",
    "tlsv1.3": "v1.3",
}

# OIDs associated with ML-DSA and Merkle Tree Certificates (RFC 9688 id-alg-unsigned,
# NIST FIPS 204 ML-DSA-44/65/87, IETF PLANTS / Cloudflare MTC extension arcs).
_OID_FRIENDLY_NAMES: Dict[str, str] = {
    "1.3.6.1.5.5.7.6.36": "id-alg-unsigned",
    "2.16.840.1.101.3.4.3.17": "ML-DSA-44",
    "2.16.840.1.101.3.4.3.18": "ML-DSA-65",
    "2.16.840.1.101.3.4.3.19": "ML-DSA-87",
    "2.16.840.1.101.3.4.4.1": "ML-KEM-512",
    "2.16.840.1.101.3.4.4.2": "ML-KEM-768",
    "2.16.840.1.101.3.4.4.3": "ML-KEM-1024",
}

_MTC_CERT_OIDS = frozenset(
    {
        "1.3.6.1.5.5.7.6.36",  # id-alg-unsigned (RFC 9688 signatureless X.509 / MTC)
        "1.3.6.1.5.5.7.1.36",  # PKIX MTC proof extension
        "1.3.6.1.4.1.44363.47",  # Cloudflare Merkle Tree Certificates root OID
    }
)

_MTC_OID_PREFIXES: Tuple[str, ...] = (
    "1.3.6.1.4.1.44363.47.",  # Cloudflare Merkle Tree Certificates arc
    "1.3.6.1.5.5.7.1.36.",
)

TLSPolicyValue = Optional[Union[str, Sequence[str]]]
TLSPolicyMap = Mapping[str, TLSPolicyValue]
TLSPolicyInput = Union[TLSPolicyMap, str]


class TLSHandshakeEvent(TypedDict):
    event: str
    component: str
    host: Optional[str]
    port: Optional[int]
    tls_version: Optional[str]
    cipher_suite: Optional[str]
    key_exchange: Optional[str]
    is_pqc: bool
    cert_sig_alg: Optional[str]
    cert_key_alg: Optional[str]
    mtc_indicated: bool


TLSHandshakeCallback = Callable[[TLSHandshakeEvent], Any]


class NormalizedTLSPolicy:
    """Validated internal representation of a declarative TLS policy."""

    def __init__(
        self,
        *,
        enable_tls12: bool,
        enable_tls13: bool,
        tls12_wildcard: bool,
        tls13_wildcard: bool,
        tls12_ciphers: Tuple[str, ...],
        tls13_ciphers: Tuple[str, ...],
        v12_effective_groups: Tuple[str, ...],
        v13_effective_groups: Tuple[str, ...],
        preferred_groups: Tuple[str, ...],
        fallback_groups: Optional[Tuple[str, ...]],
        strict_groups: bool,
    ) -> None:
        self.enable_tls12 = enable_tls12
        self.enable_tls13 = enable_tls13
        self.tls12_wildcard = tls12_wildcard
        self.tls13_wildcard = tls13_wildcard
        self.tls12_ciphers = tls12_ciphers
        self.tls13_ciphers = tls13_ciphers
        self.v12_effective_groups = v12_effective_groups
        self.v13_effective_groups = v13_effective_groups
        self.preferred_groups = preferred_groups
        self.fallback_groups = fallback_groups
        self.strict_groups = strict_groups
        self.explicit_groups: Optional[Tuple[str, ...]] = (
            preferred_groups if strict_groups else None
        )


def is_log_tls_enabled(log_tls: Optional[bool] = None) -> bool:
    if log_tls is not None:
        return bool(log_tls)
    raw = os.environ.get(LOG_TLS_ENV_VAR, "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def resolve_tls_policy_input(
    tls_policy: Optional[TLSPolicyInput] = None,
) -> TLSPolicyInput:
    if tls_policy is not None:
        return tls_policy
    env_value = os.environ.get(TLS_POLICY_ENV_VAR)
    if env_value is not None and env_value.strip():
        return env_value
    return dict(DEFAULT_TLS_POLICY)


def _validate_single_tls12_cipher(token: str) -> str:
    if token in _IANA_TO_OPENSSL_TLS12_CIPHERS:
        return _IANA_TO_OPENSSL_TLS12_CIPHERS[token]

    if token in TLS13_CIPHER_SUITES:
        raise ValueError(
            f"TLS 1.3 cipher suite {token!r} cannot be configured under 'v1.2'"
        )

    # Reject multi-cipher expressions or modifiers so policy tokens remain atomic.
    if not token or any(ch in token for ch in (":", ",", " ", ";", "!", "+")):
        raise ValueError(f"Unknown TLS 1.2 algorithm or cipher suite: {token!r}")

    probe = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    try:
        probe.set_ciphers(token)
        selected = [
            c["name"] for c in probe.get_ciphers() if c.get("protocol") != "TLSv1.3"
        ]
    except ssl.SSLError as exc:
        raise ValueError(
            f"Unknown TLS 1.2 algorithm or cipher suite: {token!r}"
        ) from exc

    if len(selected) != 1 or selected[0].upper() != token.upper():
        raise ValueError(f"Unknown TLS 1.2 algorithm or cipher suite: {token!r}")
    return selected[0]


def _parse_version_entry(
    version_key: str, raw_value: Any
) -> Tuple[bool, bool, List[str], List[str]]:
    """Return (enabled, is_wildcard, canonical_groups, ciphers) for one TLS version."""
    if raw_value is None:
        return False, False, [], []

    if isinstance(raw_value, str):
        if raw_value == "*":
            return True, True, [], []
        raise ValueError(
            f"Invalid value {raw_value!r} for {version_key!r} in tls_policy; "
            "expected '*', a list of algorithm strings, [], or None"
        )

    if isinstance(raw_value, (bytes, bytearray, Mapping)) or not isinstance(
        raw_value, Sequence
    ):
        raise ValueError(
            f"Invalid value {raw_value!r} for {version_key!r} in tls_policy; "
            "expected '*', a list of algorithm strings, [], or None"
        )

    items = list(raw_value)
    if not items:
        return False, False, [], []

    for item in items:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(
                f"Invalid algorithm token {item!r} under {version_key!r} in tls_policy"
            )

    if items == ["*"]:
        return True, True, [], []

    if "*" in items:
        raise ValueError(
            f"Wildcard '*' cannot be combined with explicit algorithms in {version_key!r}"
        )

    groups: List[str] = []
    ciphers: List[str] = []
    for raw_token in items:
        token = raw_token.strip()
        group_entry = _KNOWN_GROUPS.get(token.lower())
        if group_entry is not None:
            canonical_group, _, _, is_pqc_group = group_entry
            if version_key == "v1.2" and is_pqc_group:
                raise ValueError(
                    f"PQC key-exchange group {canonical_group!r} is only supported in TLS 1.3"
                )
            if canonical_group not in groups:
                groups.append(canonical_group)
            continue

        if version_key == "v1.2":
            cipher = _validate_single_tls12_cipher(token)
            if cipher not in ciphers:
                ciphers.append(cipher)
        else:
            if token in TLS13_CIPHER_SUITES:
                if token not in ciphers:
                    ciphers.append(token)
            else:
                raise ValueError(f"Unknown TLS 1.3 algorithm: {token!r}")

    return True, False, groups, ciphers


def parse_tls_policy(
    tls_policy: Optional[TLSPolicyInput] = None,
) -> NormalizedTLSPolicy:
    resolved = resolve_tls_policy_input(tls_policy)

    if isinstance(resolved, str):
        try:
            parsed = json.loads(resolved)
        except Exception as exc:
            raise ValueError(f"Malformed JSON in tls_policy: {exc}") from exc
        if not isinstance(parsed, Mapping):
            raise ValueError(
                "tls_policy JSON must decode to an object mapping TLS versions to policies"
            )
        policy_map: Mapping[str, Any] = parsed
    elif isinstance(resolved, Mapping):
        policy_map = resolved
    else:
        raise ValueError(
            "tls_policy must be a mapping or JSON object string, "
            f"got {type(resolved).__name__}"
        )

    normalized_raw: Dict[str, Any] = {}
    for raw_key, raw_val in policy_map.items():
        if not isinstance(raw_key, str):
            raise ValueError(f"Unknown TLS version key in tls_policy: {raw_key!r}")
        canonical_key = _VERSION_ALIASES.get(raw_key.strip().lower())
        if canonical_key is None:
            raise ValueError(
                f"Unknown TLS version key {raw_key!r} in tls_policy; "
                "supported keys are 'v1.2' and 'v1.3'"
            )
        if canonical_key in normalized_raw:
            raise ValueError(
                f"Duplicate TLS version key for {canonical_key!r} in tls_policy"
            )
        normalized_raw[canonical_key] = raw_val

    enable_12, wildcard_12, groups_12, ciphers_12 = _parse_version_entry(
        "v1.2", normalized_raw.get("v1.2")
    )
    enable_13, wildcard_13, groups_13, ciphers_13 = _parse_version_entry(
        "v1.3", normalized_raw.get("v1.3")
    )

    if not enable_12 and not enable_13:
        raise ValueError(
            "tls_policy disables all TLS protocol versions; "
            "enable at least one of 'v1.2' or 'v1.3'"
        )

    tls12_ciphers = (
        tuple(ciphers_12)
        if (enable_12 and not wildcard_12 and ciphers_12)
        else CLOUDFLARE_TLS12_CIPHERS
    )
    tls13_ciphers = (
        tuple(ciphers_13)
        if (enable_13 and not wildcard_13 and ciphers_13)
        else TLS13_CIPHER_SUITES
    )

    v12_cipher_only = enable_12 and not wildcard_12 and not groups_12
    v13_cipher_only = enable_13 and not wildcard_13 and not groups_13

    preferred_groups: Tuple[str, ...]
    fallback_groups: Optional[Tuple[str, ...]] = None
    strict_groups = False

    if enable_12 and enable_13:
        if v12_cipher_only and v13_cipher_only:
            v12_effective_groups = DEFAULT_CLASSICAL_GROUPS
            v13_effective_groups = DEFAULT_TLS13_GROUPS_PQC
            preferred_groups = DEFAULT_TLS13_GROUPS_PQC
            fallback_groups = DEFAULT_CLASSICAL_GROUPS
        elif v12_cipher_only and wildcard_13:
            v12_effective_groups = DEFAULT_CLASSICAL_GROUPS
            v13_effective_groups = DEFAULT_TLS13_GROUPS_PQC
            preferred_groups = DEFAULT_TLS13_GROUPS_PQC
            fallback_groups = DEFAULT_CLASSICAL_GROUPS
        elif wildcard_12 and v13_cipher_only:
            v12_effective_groups = DEFAULT_CLASSICAL_GROUPS
            v13_effective_groups = DEFAULT_TLS13_GROUPS_PQC
            preferred_groups = DEFAULT_TLS13_GROUPS_PQC
            fallback_groups = DEFAULT_CLASSICAL_GROUPS
        elif v12_cipher_only:
            # v1.3 has explicit groups; v1.2 is cipher-only and adopts v1.3's classical curves.
            v13_effective_groups = tuple(groups_13)
            v13_classical_groups = tuple(
                grp for grp in v13_effective_groups if not _KNOWN_GROUPS[grp.lower()][3]
            )
            if not v13_classical_groups:
                raise ValueError(
                    "Incompatible TLS 1.2 and TLS 1.3 group policies on shared SSLContext: "
                    "TLS 1.2 ECDHE requires at least one classical curve, while v1.3 "
                    f"specifies PQC-only groups {list(v13_effective_groups)!r}"
                )
            v12_effective_groups = v13_classical_groups
            preferred_groups = v13_effective_groups
            strict_groups = True
        elif v13_cipher_only:
            # v1.2 has explicit curves; cipher-only v1.3 adopts v1.2's curves with
            # default hybrid X25519MLKEM768 preferred ahead when supported.
            v12_effective_groups = tuple(groups_12)
            v13_effective_groups = ("X25519MLKEM768",) + v12_effective_groups
            preferred_groups = v13_effective_groups
            fallback_groups = v12_effective_groups
            strict_groups = True
        else:
            # Both v1.2 and v1.3 specified curve rules ('*' or explicit curve list).
            v12_effective_groups = (
                DEFAULT_CLASSICAL_GROUPS if wildcard_12 else tuple(groups_12)
            )
            v13_effective_groups = (
                DEFAULT_TLS13_GROUPS_PQC if wildcard_13 else tuple(groups_13)
            )
            v13_classical_groups = tuple(
                grp for grp in v13_effective_groups if not _KNOWN_GROUPS[grp.lower()][3]
            )
            if v13_classical_groups != v12_effective_groups:
                v12_desc = (
                    f"v1.2 '*' requires classical curves {list(v12_effective_groups)!r}"
                    if wildcard_12
                    else f"v1.2 specifies classical curves {list(v12_effective_groups)!r}"
                )
                v13_desc = (
                    f"v1.3 '*' uses classical curves {list(v13_classical_groups)!r}"
                    if wildcard_13
                    else f"v1.3 specifies classical curves {list(v13_classical_groups)!r}"
                )
                raise ValueError(
                    "Incompatible TLS 1.2 and TLS 1.3 group policies on shared SSLContext: "
                    f"{v12_desc}, while {v13_desc}"
                )
            if wildcard_13:
                preferred_groups = DEFAULT_TLS13_GROUPS_PQC
                fallback_groups = DEFAULT_CLASSICAL_GROUPS
            else:
                preferred_groups = v13_effective_groups
                strict_groups = True
    elif enable_13:
        v12_effective_groups = ()
        if wildcard_13 or v13_cipher_only:
            v13_effective_groups = DEFAULT_TLS13_GROUPS_PQC
            preferred_groups = DEFAULT_TLS13_GROUPS_PQC
            fallback_groups = DEFAULT_CLASSICAL_GROUPS
        else:
            v13_effective_groups = tuple(groups_13)
            preferred_groups = v13_effective_groups
            strict_groups = True
    else:
        v13_effective_groups = ()
        if wildcard_12 or v12_cipher_only:
            v12_effective_groups = DEFAULT_CLASSICAL_GROUPS
            preferred_groups = DEFAULT_CLASSICAL_GROUPS
        else:
            v12_effective_groups = tuple(groups_12)
            preferred_groups = v12_effective_groups
            strict_groups = True

    return NormalizedTLSPolicy(
        enable_tls12=enable_12,
        enable_tls13=enable_13,
        tls12_wildcard=wildcard_12,
        tls13_wildcard=wildcard_13,
        tls12_ciphers=tls12_ciphers,
        tls13_ciphers=tls13_ciphers,
        v12_effective_groups=v12_effective_groups,
        v13_effective_groups=v13_effective_groups,
        preferred_groups=preferred_groups,
        fallback_groups=fallback_groups,
        strict_groups=strict_groups,
    )


def _try_set_group_list(ctx: ssl.SSLContext, groups: Sequence[str]) -> bool:
    """Attempt to configure a multi-group preference list on ``ctx``.

    Returns True if applied, False if the runtime/OpenSSL rejected it.
    """
    openssl_joined = ":".join(_KNOWN_GROUPS[g.lower()][1] for g in groups)
    ecdh_joined = ":".join(_KNOWN_GROUPS[g.lower()][2] for g in groups)
    candidates = (
        (openssl_joined,)
        if openssl_joined == ecdh_joined
        else (openssl_joined, ecdh_joined)
    )

    set_groups_fn = getattr(ctx, "set_groups", None)
    if callable(set_groups_fn):
        for candidate in candidates:
            try:
                set_groups_fn(candidate)
                return True
            except (ValueError, ssl.SSLError):
                continue
        return False

    for candidate in candidates:
        try:
            ctx.set_ecdh_curve(candidate)
            return True
        except (ValueError, ssl.SSLError):
            continue
    return False


def _apply_explicit_groups(ctx: ssl.SSLContext, groups: Sequence[str]) -> None:
    if _try_set_group_list(ctx, groups):
        return

    set_groups_fn = getattr(ctx, "set_groups", None)
    if callable(set_groups_fn):
        raise ValueError(
            f"Interpreter SSL module ({ssl.OPENSSL_VERSION}) does not support "
            f"requested TLS group(s): {', '.join(groups)}"
        )

    # Python < 3.14 exposes only single-curve SSLContext.set_ecdh_curve().
    # Verify every explicitly requested group is supported before configuring.
    ecdh_names = [_KNOWN_GROUPS[g.lower()][2] for g in groups]
    for canonical, ecdh_name in zip(groups, ecdh_names):
        probe = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        try:
            probe.set_ecdh_curve(ecdh_name)
        except (ValueError, ssl.SSLError) as exc:
            raise ValueError(
                f"Interpreter SSL module ({ssl.OPENSSL_VERSION}) cannot support "
                f"requested TLS group {canonical!r}"
            ) from exc

    try:
        ctx.set_ecdh_curve(ecdh_names[0])
    except (ValueError, ssl.SSLError) as exc:
        raise ValueError(
            f"Interpreter SSL module ({ssl.OPENSSL_VERSION}) cannot support "
            f"requested TLS group(s): {', '.join(groups)}"
        ) from exc


def apply_tls_policy(
    ctx: ssl.SSLContext,
    tls_policy: Optional[TLSPolicyInput] = None,
) -> ssl.SSLContext:
    policy = parse_tls_policy(tls_policy)

    ctx.minimum_version = (
        ssl.TLSVersion.TLSv1_2 if policy.enable_tls12 else ssl.TLSVersion.TLSv1_3
    )
    ctx.maximum_version = (
        ssl.TLSVersion.TLSv1_3 if policy.enable_tls13 else ssl.TLSVersion.TLSv1_2
    )

    try:
        ctx.set_ciphers(":".join(policy.tls12_ciphers))
    except ssl.SSLError as exc:
        raise ValueError(
            f"Failed to configure TLS 1.2 ciphers {policy.tls12_ciphers!r}: {exc}"
        ) from exc

    if policy.enable_tls13 and not policy.tls13_wildcard:
        set_ciphersuites_fn = getattr(ctx, "set_ciphersuites", None)
        if callable(set_ciphersuites_fn):
            try:
                set_ciphersuites_fn(":".join(policy.tls13_ciphers))
            except (ValueError, ssl.SSLError) as exc:
                raise ValueError(
                    f"Failed to configure TLS 1.3 cipher suites {policy.tls13_ciphers!r}: {exc}"
                ) from exc

    if not policy.strict_groups:
        # Prefer hybrid PQC X25519MLKEM768 first when TLS 1.3 is enabled,
        # gracefully falling back to classical ECDHE curves on OpenSSL 3.0 /
        # LibreSSL or Python < 3.14 where SSLContext retains OpenSSL's defaults.
        if not _try_set_group_list(ctx, policy.preferred_groups):
            if policy.fallback_groups is not None:
                _try_set_group_list(ctx, policy.fallback_groups)
    elif policy.fallback_groups is not None:
        # Explicit classical curves on v1.2 combined with cipher-only v1.3:
        # prefer X25519MLKEM768 ahead of v1.2's curves when supported, falling
        # back to strictly enforcing v1.2's explicit classical curves.
        if not _try_set_group_list(ctx, policy.preferred_groups):
            _apply_explicit_groups(ctx, policy.fallback_groups)
    else:
        _apply_explicit_groups(ctx, policy.preferred_groups)

    return ctx


def build_ssl_context(
    tls_policy: Optional[TLSPolicyInput] = None,
    *,
    cafile: Optional[str] = None,
    capath: Optional[str] = None,
) -> ssl.SSLContext:
    # Validate policy before constructing context so invalid inputs fail fast.
    parse_tls_policy(tls_policy)

    if cafile is not None or capath is not None:
        ctx = ssl.create_default_context(cafile=cafile, capath=capath)
    elif os.environ.get("SSL_CERT_FILE"):
        ctx = ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"])
    elif os.environ.get("SSL_CERT_DIR"):
        ctx = ssl.create_default_context(capath=os.environ["SSL_CERT_DIR"])
    else:
        ctx = ssl.create_default_context(cafile=certifi.where())

    return apply_tls_policy(ctx, tls_policy)


def _oid_display_name(oid: x509.ObjectIdentifier) -> str:
    dotted = oid.dotted_string
    if dotted in _OID_FRIENDLY_NAMES:
        return _OID_FRIENDLY_NAMES[dotted]
    name = getattr(oid, "_name", None)
    if isinstance(name, str) and name and name != "Unknown OID":
        return name
    return dotted


def _oid_indicates_mtc(dotted: str) -> bool:
    if dotted in _MTC_CERT_OIDS:
        return True
    return any(dotted.startswith(prefix) for prefix in _MTC_OID_PREFIXES)


def inspect_peer_certificate_der(
    der_bytes: Optional[bytes],
) -> Tuple[Optional[str], Optional[str], bool]:
    if not der_bytes:
        return None, None, False

    try:
        cert = x509.load_der_x509_certificate(der_bytes)
    except Exception:
        return None, None, False

    sig_oid = cert.signature_algorithm_oid
    cert_sig_alg = _oid_display_name(sig_oid)

    pub_oid = getattr(cert, "public_key_algorithm_oid", None)
    cert_key_alg: Optional[str]
    if pub_oid is not None:
        cert_key_alg = _oid_display_name(pub_oid)
    else:
        try:
            cert_key_alg = type(cert.public_key()).__name__
        except Exception:
            cert_key_alg = None

    mtc_indicated = _oid_indicates_mtc(sig_oid.dotted_string)
    if not mtc_indicated and pub_oid is not None:
        mtc_indicated = _oid_indicates_mtc(pub_oid.dotted_string)

    if not mtc_indicated:
        try:
            for ext in cert.extensions:
                if _oid_indicates_mtc(ext.oid.dotted_string):
                    mtc_indicated = True
                    break
        except Exception:
            pass

    return cert_sig_alg, cert_key_alg, mtc_indicated


def _extract_negotiated_group(ssl_obj: Any) -> Tuple[Optional[str], bool]:
    raw_group: Optional[str] = None
    for candidate in (ssl_obj, getattr(ssl_obj, "owner", None)):
        if candidate is None:
            continue
        for attr_name in ("group", "shared_curve", "ecdh_curve"):
            method = getattr(candidate, attr_name, None)
            if callable(method):
                try:
                    value = method()
                except Exception:
                    value = None
                if isinstance(value, tuple) and value:
                    value = value[0]
                if isinstance(value, str) and value:
                    raw_group = value
                    break
        if raw_group:
            break

    if not raw_group:
        return None, False

    known = _KNOWN_GROUPS.get(raw_group.strip().lower())
    if known is not None:
        return known[0], known[3]

    upper = raw_group.upper()
    is_pqc = "MLKEM" in upper or "ML-KEM" in upper or "KYBER" in upper
    return raw_group, is_pqc


def extract_tls_handshake_event(
    ssl_obj: Any,
    *,
    host: Optional[str] = None,
    port: Optional[int] = None,
) -> TLSHandshakeEvent:
    tls_version: Optional[str] = None
    try:
        tls_version = ssl_obj.version()
    except Exception:
        tls_version = None

    cipher_suite: Optional[str] = None
    try:
        cipher_info = ssl_obj.cipher()
        if isinstance(cipher_info, tuple) and cipher_info:
            cipher_suite = cipher_info[0]
    except Exception:
        cipher_suite = None

    key_exchange, is_pqc = _extract_negotiated_group(ssl_obj)

    der_cert: Optional[bytes] = None
    try:
        der_cert = ssl_obj.getpeercert(True)
    except Exception:
        der_cert = None

    cert_sig_alg, cert_key_alg, mtc_indicated = inspect_peer_certificate_der(der_cert)

    return {
        "event": "tls_handshake",
        "component": "python-sdk",
        "host": host,
        "port": port,
        "tls_version": tls_version,
        "cipher_suite": cipher_suite,
        "key_exchange": key_exchange,
        "is_pqc": is_pqc,
        "cert_sig_alg": cert_sig_alg,
        "cert_key_alg": cert_key_alg,
        "mtc_indicated": mtc_indicated,
    }


def _has_active_non_null_handler(logger: logging.Logger) -> bool:
    current: Optional[logging.Logger] = logger
    while current is not None:
        for handler in current.handlers:
            if not isinstance(handler, logging.NullHandler):
                return True
        if not current.propagate:
            break
        current = current.parent
    return False


def _emit_tls_log(payload: TLSHandshakeEvent, *, explicit_log_tls: bool) -> None:
    serialized = json.dumps(payload, separators=(",", ":"))
    extra = dict(payload)
    extra["tls_handshake"] = dict(payload)

    if explicit_log_tls:
        prev_level = TLS_LOGGER.level
        restore_level = prev_level == logging.NOTSET and not TLS_LOGGER.isEnabledFor(
            logging.INFO
        )
        has_handler = _has_active_non_null_handler(TLS_LOGGER)
        if restore_level:
            TLS_LOGGER.setLevel(logging.INFO)
        try:
            TLS_LOGGER.info(serialized, extra=extra)
        finally:
            if restore_level:
                TLS_LOGGER.setLevel(prev_level)
        if not has_handler:
            try:
                sys.stderr.write(serialized + "\n")
                sys.stderr.flush()
            except Exception:
                pass
    elif TLS_LOGGER.isEnabledFor(logging.DEBUG):
        TLS_LOGGER.debug(serialized, extra=extra)


class _HandshakeTracker:
    """Deduplicates TLS telemetry so pooled HTTP connections log once per handshake."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._weak_seen: "weakref.WeakSet[Any]" = weakref.WeakSet()
        self._fallback_ids: List[int] = []

    def mark_if_new(self, network_stream: Any, ssl_obj: Any) -> bool:
        anchor = getattr(ssl_obj, "owner", None) or ssl_obj
        with self._lock:
            for candidate in (anchor, network_stream):
                if candidate is None:
                    continue
                try:
                    if candidate in self._weak_seen:
                        return False
                    self._weak_seen.add(candidate)
                    return True
                except TypeError:
                    continue

            obj_id = id(ssl_obj)
            if obj_id in self._fallback_ids:
                return False
            self._fallback_ids.append(obj_id)
            if len(self._fallback_ids) > 256:
                self._fallback_ids = self._fallback_ids[-128:]
            return True


def build_httpx_tls_event_hooks(
    *,
    log_tls: Optional[bool] = None,
    on_tls_handshake: Optional[TLSHandshakeCallback] = None,
    is_async: bool = False,
) -> Dict[str, List[Callable[..., Any]]]:
    tracker = _HandshakeTracker()

    def _collect(response: httpx.Response) -> Optional[TLSHandshakeEvent]:
        explicit_log = is_log_tls_enabled(log_tls)
        if (
            not explicit_log
            and on_tls_handshake is None
            and not TLS_LOGGER.isEnabledFor(logging.DEBUG)
        ):
            return None

        network_stream = response.extensions.get("network_stream")
        if network_stream is None:
            return None

        get_extra_info = getattr(network_stream, "get_extra_info", None)
        if not callable(get_extra_info):
            return None

        ssl_obj = get_extra_info("ssl_object")
        if ssl_obj is None:
            return None

        if not tracker.mark_if_new(network_stream, ssl_obj):
            return None

        host: Optional[str] = None
        port: Optional[int] = None
        req = getattr(response, "_request", None)
        if req is not None and getattr(req, "url", None) is not None:
            host = req.url.host
            port = req.url.port

        payload = extract_tls_handshake_event(ssl_obj, host=host, port=port)
        if explicit_log or TLS_LOGGER.isEnabledFor(logging.DEBUG):
            _emit_tls_log(payload, explicit_log_tls=explicit_log)
        return payload

    if is_async:

        async def _on_response_async(response: httpx.Response) -> None:
            try:
                payload = _collect(response)
            except Exception:
                return
            if payload is not None and on_tls_handshake is not None:
                try:
                    maybe_coro = on_tls_handshake(dict(payload))  # type: ignore[arg-type]
                    if inspect.isawaitable(maybe_coro):
                        await maybe_coro
                except asyncio.CancelledError:
                    raise
                except Exception:
                    TLS_LOGGER.debug(
                        "on_tls_handshake callback raised an exception",
                        exc_info=True,
                    )

        return {"response": [_on_response_async]}

    def _on_response_sync(response: httpx.Response) -> None:
        try:
            payload = _collect(response)
        except Exception:
            return
        if payload is not None and on_tls_handshake is not None:
            try:
                on_tls_handshake(dict(payload))  # type: ignore[arg-type]
            except Exception:
                TLS_LOGGER.debug(
                    "on_tls_handshake callback raised an exception",
                    exc_info=True,
                )

    return {"response": [_on_response_sync]}
