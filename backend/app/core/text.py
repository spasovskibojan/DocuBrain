def storable_text(value: str) -> str:
    """Drops what Postgres cannot store: NUL characters and halves of a broken emoji."""
    return value.replace("\x00", "").encode("utf-8", "ignore").decode("utf-8")
