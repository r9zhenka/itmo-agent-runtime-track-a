from typing import List


def below_zero(operations: List[int]) -> bool:
    """Return True if the account balance falls below zero at any point.

    The account starts with a zero balance.

    >>> below_zero([1, 2, 3])
    False
    >>> below_zero([1, 2, -4, 5])
    True
    """
    balance = 0

    for operation in operations:
        balance += operation
        if balance < 0:
            return True

    return False


if __name__ == "__main__":
    import doctest
    doctest.testmod()
