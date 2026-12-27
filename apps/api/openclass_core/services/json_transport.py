"""Negotiate compression for authorized responses."""


def accepts_gzip(accept_encoding: str) -> bool:
    if isinstance(accept_encoding, str):
        for item in accept_encoding.lower().split(","):
            parts = [part.strip() for part in item.split(";")]
            if parts[0] == "gzip":
                try:
                    quality = next((float(part[2:]) for part in parts[1:] if part.startswith("q=")), 1.0)
                    return 0 < quality <= 1
                except ValueError:
                    return False
    return False
