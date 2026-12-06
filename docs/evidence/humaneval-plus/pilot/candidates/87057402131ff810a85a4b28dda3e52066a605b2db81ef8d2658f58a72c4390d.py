def is_multiply_prime(a):
    """Return True if a is the product of exactly three prime numbers."""
    if a < 8:
        return False

    count = 0
    n = a
    divisor = 2

    while divisor * divisor <= n:
        while n % divisor == 0:
            n //= divisor
            count += 1
            if count > 3:
                return False
        divisor += 1

    if n > 1:
        count += 1

    return count == 3
