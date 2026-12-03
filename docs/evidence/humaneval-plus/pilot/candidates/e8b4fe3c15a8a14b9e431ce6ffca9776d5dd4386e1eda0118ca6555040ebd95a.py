import math

def intersection(interval1, interval2):
    start1, end1 = interval1
    start2, end2 = interval2

    start = max(start1, start2)
    end = min(end1, end2)

    if start > end:
        return "NO"

    length = end - start

    if length <= 1:
        return "NO"

    for divisor in range(2, math.isqrt(length) + 1):
        if length % divisor == 0:
            return "NO"

    return "YES"


if __name__ == "__main__":
    print(intersection((1, 2), (2, 3)))       # NO
    print(intersection((-1, 1), (0, 4)))      # NO
    print(intersection((-3, -1), (-5, 5)))    # YES
