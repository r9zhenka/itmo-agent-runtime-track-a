import re

def fruit_distribution(s, n):
    """
    Return the number of mango fruits in the basket.

    The string s contains the number of apples and oranges, e.g.
    "5 apples and 6 oranges". The integer n is the total number of fruits.
    """
    numbers = list(map(int, re.findall(r"\d+", s)))
    apples, oranges = numbers[0], numbers[1]
    return n - apples - oranges


if __name__ == "__main__":
    print(fruit_distribution("5 apples and 6 oranges", 19))      # 8
    print(fruit_distribution("0 apples and 1 oranges", 3))       # 2
    print(fruit_distribution("2 apples and 3 oranges", 100))     # 95
    print(fruit_distribution("100 apples and 1 oranges", 120))   # 19
