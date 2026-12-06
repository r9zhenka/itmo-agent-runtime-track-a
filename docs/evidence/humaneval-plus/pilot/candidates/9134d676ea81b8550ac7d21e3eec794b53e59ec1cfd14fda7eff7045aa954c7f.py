def histogram(test):
    """Given a string representing space separated lowercase letters, return a dictionary
    of the letter with the most repetition and containing the corresponding count.
    If several letters have the same occurrence, return all of them.
    """
    counts = {}

    for letter in test.split():
        counts[letter] = counts.get(letter, 0) + 1

    if not counts:
        return {}

    max_count = max(counts.values())

    return {
        letter: count
        for letter, count in counts.items()
        if count == max_count
    }


if __name__ == "__main__":
    assert histogram('a b c') == {'a': 1, 'b': 1, 'c': 1}
    assert histogram('a b b a') == {'a': 2, 'b': 2}
    assert histogram('a b c a b') == {'a': 2, 'b': 2}
    assert histogram('b b b b a') == {'b': 4}
    assert histogram('') == {}

    print("All tests passed")
