"""OpenSSH Ed25519 attestations of local replays. No payment keys or authority."""

from __future__ import annotations

import os
import re
import subprocess
from base64 import b64decode
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from .business import SHA, require
from .harness import atomic
from .memory import exclusive
from .shadow import revision, settlement
from .trials import digest, encode

NAMESPACE = "capability-engines.lift.v1"
SCOPES = ("public_check", "buyer_control", "buyer_holdout")
ROLES = ("admin", "acceptance", "collection", "provider", "reconciliation")


def rails(pins=None):
    """Check configuration shape only. Enrollment and funding belong to the operator."""
    pins = {} if pins is None else pins
    require(type(pins) is dict, "expected a public issuer map")
    valid = (
        set(pins) == set(ROLES)
        and all(
            type(v) is str and SHA.fullmatch(v) and int(v, 16) for v in pins.values()
        )
        and len(set(pins.values())) == len(ROLES)
    )
    return dict(
        issuersConfigured=bool(valid),
        required_issuers=list(ROLES),
        configuration="public_pins_only" if valid else "missing_or_invalid_public_pins",
        issuer_identity_verified=False,
        payment_configured=False,
        checkout_enabled=False,
        external_order=None,
        paid_micros=0,
        authorized=False,
    )


def ssh(*args, data=b""):
    # No agent, home config, inherited username or network. Only local file keys.
    return subprocess.run(
        ["/usr/bin/ssh-keygen", *args],
        input=data,
        capture_output=True,
        check=True,
        timeout=4,
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
    ).stdout


def fingerprint(public):
    require(
        type(public) is str and re.fullmatch(r"ssh-ed25519 [A-Za-z0-9+/]{68}", public),
        "expected a bare Ed25519 public key",
    )
    wire = b64decode(public.split()[1], validate=True)
    require(
        len(wire) == 51 and wire.startswith(b"\0\0\0\x0bssh-ed25519\0\0\0\x20"),
        "wrong key type",
    )
    return sha256(wire).hexdigest()


def keypair(state):
    key = state / "replay_ed25519"
    with exclusive(key):
        if not key.exists():
            with TemporaryDirectory(dir=state) as td:
                fresh = Path(td) / "signer"
                ssh("-q", "-t", "ed25519", "-N", "", "-C", "local-replay", "-f", fresh)
                atomic(key, fresh.read_bytes())
        require(
            key.is_file()
            and key.stat().st_mode & 0o077 == 0
            and key.stat().st_uid == os.getuid()
            and key.stat().st_nlink == 1,
            "unsafe private signer",
        )
        public = " ".join(ssh("-y", "-P", "", "-f", key).decode().split()[:2])
        fingerprint(public)
        return key, public


def identity(state):
    _, public = keypair(state)
    return dict(
        public_key=public, signer_sha256=fingerprint(public), authority="buyer_local"
    )


def payload(trial, scope, public):
    require(scope in SCOPES, "unknown comparison scope")
    due = settlement(trial)
    terms = trial["quote"]["terms"]
    require(terms["revision"] == revision(), "different installed release")
    # The public exercises deliberately use non-commercial principals. Even a
    # positive demonstration cannot supply the buyer/seller IDs for a paid grant.
    if scope != "buyer_holdout":
        require(
            terms["buyer"] == "example-buyer" and terms["seller"] == "example-seller",
            "unexpected public terms",
        )
    return dict(
        protocol=NAMESPACE,
        scope=scope,
        signer_sha256=fingerprint(public),
        authority="buyer_local",
        replayed=True,
        trial=trial,
        settlement=due,
        install=dict(
            operation=terms["operation"],
            revision=terms["revision"],
            decision="eligible" if due["status"] == "verified_lift" else "evicted",
            active=False,
        ),
        order=dict(
            status="offer_only" if due["amount_micros"] else "no_charge",
            currency="USD",
            request=trial["result"]["commitment"],
            external_order=None,
            paid_micros=0,
            authorized=False,
        ),
    )


def verify(envelope, pin):
    """Trust the caller's independent pin, never a key asserted by the envelope."""
    require(
        type(envelope) is dict
        and set(envelope) == {"public_key", "signature", "payload"}
        and len(encode(envelope)) <= 65536,
        "invalid signed envelope",
    )
    public = envelope["public_key"]
    require(fingerprint(public) == pin, "signer not trusted")
    body = envelope["payload"]
    sig = envelope["signature"]
    require(
        type(sig) is str
        and sig.startswith("-----BEGIN SSH SIGNATURE-----\n")
        and sig.endswith("-----END SSH SIGNATURE-----\n")
        and len(sig) < 1024,
        "invalid SSH signature",
    )
    with TemporaryDirectory() as td:
        allowed = Path(td) / "allowed_signers"
        signature = Path(td) / "receipt.sig"
        allowed.write_text("buyer " + public + "\n")
        signature.write_text(sig)
        ssh(
            "-Y",
            "verify",
            "-n",
            NAMESPACE,
            "-I",
            "buyer",
            "-f",
            allowed,
            "-s",
            signature,
            data=encode(body),
        )
    require(
        encode(body) == encode(payload(body["trial"], body["scope"], public)),
        "aggregate fields differ from recomputed decision",
    )
    return dict(
        signature_verified=True,
        signer_sha256=pin,
        scope=body["scope"],
        receipt_sha256=digest(envelope),
        **body["settlement"],
    )


def attest(state, trial, replay, scope):
    require(encode(trial) == encode(replay), "did not reproduce")
    key, public = keypair(state)
    body = payload(trial, scope, public)
    sig = ssh("-Y", "sign", "-n", NAMESPACE, "-f", key, data=encode(body))
    signed = dict(public_key=public, signature=sig.decode(), payload=body)
    verify(signed, fingerprint(public))
    return signed


def intent(envelope, pin, grant, beneficiary, purpose):
    """Produce the exact unsigned request for an operator. Never submit it."""
    result = verify(envelope, pin)
    body = envelope["payload"]
    terms = body["trial"]["quote"]["terms"]
    require(
        body["scope"] == "buyer_holdout"
        and result["status"] == "verified_lift"
        and 0 < result["amount_micros"] <= 10**15,
        "no sellable buyer result",
    )
    require(
        all(
            type(v) is str and SHA.fullmatch(v)
            for v in (grant, beneficiary, purpose, terms["buyer"], terms["seller"])
        )
        and beneficiary != terms["seller"],
        "opaque commercial references required",
    )
    return dict(
        command=dict(
            op="order",
            grant=grant,
            buyer=terms["buyer"],
            beneficiary=beneficiary,
            purpose=purpose,
            request=body["order"]["request"],
            maxMicros=result["amount_micros"],
        ),
        status="requires_operator_approval",
        external_order=None,
        signed_receipt_sha256=result["receipt_sha256"],
        paid_micros=0,
        authorized=False,
    )
