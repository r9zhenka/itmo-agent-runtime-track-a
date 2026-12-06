def is_prime(n: int) -> bool:
    if n < 2:
        return False
    if n in (2, 3):
        return True
    if n % 2 == 0:
        return False

    divisor = 3
    while divisor * divisor <= n:
        if n % divisor == 0:
            return False
        divisor += 2

    return True


def words_in_sentence(sentence: str) -> str:
    return " ".join(
        word for word in sentence.split()
        if is_prime(len(word))
    )


if __name__ == "__main__":
    import sys

    sentence = sys.stdin.read().strip()
    if sentence:
        print(words_in_sentence(sentence))
