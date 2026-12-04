"""Who is calling: a Wusool team member signed in through Cloudflare Access."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SignedInUser:
    # The Attio workspace member id: the key other modules attribute writes to.
    id: str
    name: str
    email: str
