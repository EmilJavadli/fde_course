"""The code we want to test."""
from rates import RateClient, fetch_rate


def to_eur(amount: float, currency: str, client: RateClient) -> float:
    if currency == "EUR":
        return amount                      # No rate needed
    rate = client.get_rate(currency)
    if rate <= 0:
        raise ValueError(f"Invalid rate for {currency}: {rate}")
    return round(amount * rate, 2)


def to_eur_with_retry(amount: float, currency: str, client: RateClient, attempts: int = 3) -> float:
    for _ in range(attempts):
        try:
            return to_eur(amount, currency, client)
        except TimeoutError:
            continue
    raise TimeoutError(f"Rate service unavailable after {attempts} attempts")


def to_eur_global(amount: float, currency: str) -> float:
    """Same idea, but uses a module-level function instead of an injected client."""
    return round(amount * fetch_rate(currency), 2)


