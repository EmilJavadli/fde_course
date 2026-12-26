"""Pretend this module talks to a real exchange-rate API over the network."""


class RateClient:
    def get_rate(self, currency: str) -> float:
        raise RuntimeError("Real network call - not allowed in tests!")


def fetch_rate(currency: str) -> float:
    raise RuntimeError("Real network call - not allowed in tests!")



