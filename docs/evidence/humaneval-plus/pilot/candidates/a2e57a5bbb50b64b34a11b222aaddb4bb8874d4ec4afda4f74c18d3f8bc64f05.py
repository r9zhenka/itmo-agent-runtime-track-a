from typing import List


def separate_paren_groups(paren_string: str) -> List[str]:
    """Separate balanced top-level parenthesis groups.

    >>> separate_paren_groups('( ) (( )) (( )( ))')
    ['()', '(())', '(()())']
    """
    groups: List[str] = []
    current: List[str] = []
    balance = 0

    for char in paren_string:
        if char.isspace():
            continue

        if char == '(':
            balance += 1
            current.append(char)
        elif char == ')':
            balance -= 1
            current.append(char)

            if balance == 0:
                groups.append(''.join(current))
                current = []

    return groups


if __name__ == "__main__":
    print(separate_paren_groups('( ) (( )) (( )( ))'))
