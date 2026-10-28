def is_prime(num: int) -> bool:
    """Checks if a number is prime."""
    if num < 2:
        return False
    for i in range(2, int(num**0.5) + 1):
        if num % i == 0:
            return False
    return True

def get_n_primes(n: int) -> list[int]:
    """Returns a list of the first n prime numbers."""
    if n <= 0:
        return []
    primes = []
    candidate = 2
    while len(primes) < n:
        if is_prime(candidate):
            primes.append(candidate)
        candidate += 1
    return primes

if __name__ == "__main__":
    print(get_n_primes(10))
