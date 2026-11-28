"""Put a payment card in an H Company vault, so a checkout agent can fill card fields without ever seeing the digits.

Run on your laptop, inside the venv:
  python scripts/card_vault.py --shop-url https://www.example-shop.co.uk [--shop-url https://pay.example.com ...]
Use a single-use or spend-limited virtual card. You type the details into hidden prompts; they go straight to
H Company's vault over HTTPS and are never printed, logged or written to disk here. It prints only the vault id: put
it in .env.local as GIST_PAYMENT_VAULT=<id>. Delete the vault afterwards (H Company platform, Vaults).

How the card maps onto the vault item's fields (the agent fills them with fill_secret_at):
  username = name on card    password = card number    email = expiry (MM/YY)    api_key = security code (CVC)
The item's URLs are the sites it may be used on: the shop(s) you pass plus the common card-payment frames
(Stripe, Adyen, Braintree, Checkout.com, Worldpay), since card fields usually sit in one of those.
"""
from __future__ import annotations
import argparse, getpass, re, sys, time
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit(f"Needs Python 3.10 or newer (you have {sys.version.split()[0]}). Use the venv: .venv/bin/python")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.server import load_env_file  # noqa: E402

load_env_file(ROOT / ".env.local")

PAYMENT_FRAMES = [
    "https://js.stripe.com", "https://checkout.stripe.com",
    "https://checkoutshopper-live.adyen.com", "https://checkoutshopper-live-uk.adyen.com",
    "https://assets.braintreegateway.com", "https://payments.braintree-api.com", "https://api.braintreegateway.com",
    "https://js.checkout.com", "https://secure.worldpay.com", "https://payments.worldpay.com",
]


def _luhn(digits: str) -> bool:
    total, odd = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if odd:
            d = d * 2 - 9 if d > 4 else d * 2
        total, odd = total + d, not odd
    return total % 10 == 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Store a card in an H Company vault for checkout agents.")
    ap.add_argument("--shop-url", action="append", default=[], help="https URL of a shop (repeatable)")
    args = ap.parse_args()
    shops = [u.rstrip("/") for u in args.shop_url if u.startswith("https://")]
    if not shops:
        print("Give at least one shop: --shop-url https://www.example-shop.co.uk")
        return 1
    name = getpass.getpass("Name on card (hidden): ").strip()
    number = re.sub(r"\D", "", getpass.getpass("Card number (hidden): "))
    expiry = getpass.getpass("Expiry MM/YY (hidden): ").strip()
    cvc = getpass.getpass("Security code (hidden): ").strip()
    if not (name and 12 <= len(number) <= 19 and _luhn(number)):
        print("That card number doesn't look right (it failed the card checksum). Nothing was stored.")
        return 1
    if not re.fullmatch(r"(0[1-9]|1[0-2])/\d{2}", expiry) or not re.fullmatch(r"\d{3,4}", cvc):
        print("Expiry must be MM/YY and the security code 3 or 4 digits. Nothing was stored.")
        return 1
    from hai_agents import Client, VaultCreateRequestProviderConfig_Internal
    client = Client()
    vault = client.vaults.create_vault(name=f"gist-card-{int(time.time())}",
                                       provider_config=VaultCreateRequestProviderConfig_Internal())
    client.vaults.create_vault_item(vault.id, name="Payment card", urls=shops + PAYMENT_FRAMES,
                                    values={"username": name, "password": number, "email": expiry, "api_key": cvc})
    del name, number, expiry, cvc
    print(f"Card vault ready. Add this line to .env.local:\nGIST_PAYMENT_VAULT={vault.id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
