"""One human handoff. The agent can neither choose a merchant nor create a charge."""

import json
import re
import time
from hashlib import sha256
from urllib.parse import urlsplit

from .business import SHA, require
from .receipts import rails

PAGE = "https://tradesdata.github.io/capability-engines/credits/"


def canonical(value):
    # Exact encoding of the collection host's marketplace/1 claims.
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def handoff(bundle=None, pins=None):
    details = {
        "currency": "USD",
        "expires_at": None,
        "funding": "prepaid",
        "ccc_days": 0,
        "authorized": False,
        "paid_micros": 0,
        "external_order": None,
    }
    if bundle is None:
        return dict(url=PAGE, status="requires_approved_checkout", **details)
    require(
        type(bundle) is dict and set(bundle) == {"approval", "link"}, "invalid bundle"
    )
    require(rails(pins)["issuersConfigured"], "independent public pins required")
    # Only operators provisioning signed links need the optional verification library.
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    def verify(role, claim, proof):
        require(SHA.fullmatch(proof["event"]), "invalid event")
        body = {
            "scope": "marketplace/1",
            "currency": "USD",
            "unit": "micros",
            "event": proof["event"],
            "claim": claim,
        }
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(pins[role]))
        try:
            key.verify(bytes.fromhex(proof["signature"]), canonical(body))
        except InvalidSignature as error:
            raise ValueError("untrusted checkout") from error

    approval, link = bundle["approval"], bundle["link"]
    intent = approval["intent"]
    verify(
        "admin",
        {"op": "topup", "intent": intent, "proposal": approval["proposal"]},
        approval["proof"],
    )
    claim = link["claim"]
    verify("collection", claim, link["proof"])
    amount = intent["amountMicros"]
    url = claim["url"]
    parsed = urlsplit(url)
    require(
        intent["scope"] == "marketplace-credit/1"
        and SHA.fullmatch(approval["proposal"])
        and SHA.fullmatch(intent["reference"])
        and set(intent["principal"]) == {"buyer", "beneficiary", "purpose"}
        and all(SHA.fullmatch(value) for value in intent["principal"].values())
        and re.fullmatch("acct_[A-Za-z0-9]+", intent["account"])
        and re.fullmatch("cus_[A-Za-z0-9]+", intent["customer"])
        and claim["op"] == "checkout"
        and claim["ref"] == sha256(canonical(intent)).hexdigest()
        and all(
            claim[k] == intent[k]
            for k in ("principal", "account", "amountMicros", "expires")
        )
        and type(amount) is int
        and 500000 <= amount <= 999999990000
        and amount % 10000 == 0
        and type(intent["expires"]) is int
        and intent["expires"] > time.time() * 1000
        and re.fullmatch("cs_live_[A-Za-z0-9]+", claim["session"])
        and parsed.scheme == "https"
        and parsed.netloc == "checkout.stripe.com"
        and parsed.path == "/c/pay/" + claim["session"]
        and not re.search(r"[\x00-\x20\\]", url),
        "expired or misdirected checkout",
    )
    return dict(
        url=url,
        status="human_checkout",
        amount_micros=amount,
        checkout_expires_ms=intent["expires"],
        **details,
    )
