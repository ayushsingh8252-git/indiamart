"""Create .env from .env.example with fresh secrets. Never overwrites an existing .env."""

import base64
import secrets
from pathlib import Path

root = Path(__file__).resolve().parent.parent
target = root / ".env"

generated = {
    "POSTGRES_PASSWORD": secrets.token_hex(24),
    "JWT_SECRET": secrets.token_hex(32),
    "FERNET_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
}

text = (root / ".env.example").read_text(encoding="utf-8")
for name, value in generated.items():
    empty = f"\n{name}=\n"
    if empty not in text:
        raise SystemExit(f"{name} is missing from .env.example")
    text = text.replace(empty, f"\n{name}={value}\n")

try:
    with target.open("x", encoding="utf-8", newline="\n") as file:
        file.write(text)
except FileExistsError:
    raise SystemExit(".env already exists; left unchanged.") from None
print("Created .env")
