"""Which addresses count as one person when signing in."""


def email_aliases(email: str, domains: tuple[str, ...]) -> tuple[str, ...]:
    """The address first, then the same name at each other team domain.

    An address outside the team domains has no aliases.
    """
    address = email.lower()
    name, _, domain = address.rpartition("@")
    if domain not in domains:
        return (address,)
    return (address, *(f"{name}@{other}" for other in domains if other != domain))
