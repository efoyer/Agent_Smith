def is_prime(n):
    if n <= 1:
        return False
    for i in range(2, int(n**0.5) + 1):
        if n % i == 0:
            return False
    return True

def find_n_primes(n):
    count = 0
    num = 2
    while count < n:
        if is_prime(num):
            count += 1
        if count == n:
            break
        num += 1
    return num

print(find_n_primes(10))  # Output: 4