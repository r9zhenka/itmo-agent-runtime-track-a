def sorted_list_sum(lst):
    """
    Remove strings with odd lengths, then return the remaining strings sorted
    by length ascending, and alphabetically for words of the same length.
    """
    return sorted(
        (word for word in lst if len(word) % 2 == 0),
        key=lambda word: (len(word), word)
    )


# Alias matching the examples in the docstring
list_sort = sorted_list_sum


if __name__ == "__main__":
    assert sorted_list_sum(["aa", "a", "aaa"]) == ["aa"]
    assert sorted_list_sum(["ab", "a", "aaa", "cd"]) == ["ab", "cd"]
    print("All tests passed.")
