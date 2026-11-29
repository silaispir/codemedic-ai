def unit_price_cents(total_cents: int, quantity: int) -> int:
    """Return the unit price for a quote in whole cents."""
    return total_cents // quantity
