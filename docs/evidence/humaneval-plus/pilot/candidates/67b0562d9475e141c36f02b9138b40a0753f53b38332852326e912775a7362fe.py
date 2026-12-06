def is_nested(string):
    '''
    Create a function that takes a string as input which contains only square brackets.
    The function should return True if and only if there is a valid subsequence of brackets 
    where at least one bracket in the subsequence is nested.

    is_nested('[[]]') ➞ True
    is_nested('[]]]]]]][[[[[]') ➞ False
    is_nested('[][]') ➞ False
    is_nested('[]') ➞ False
    is_nested('[[][]]') ➞ True
    is_nested('[[]][[') ➞ True
    '''
    # A nested valid subsequence exists exactly when the string contains
    # two opening brackets followed (not necessarily consecutively) by
    # two closing brackets: "[", "[", "]", "]".
    state = 0
    for char in string:
        if state == 0:
            if char == '[':
                state = 1
        elif state == 1:
            if char == '[':
                state = 2
        elif state == 2:
            if char == ']':
                state = 3
        elif state == 3:
            if char == ']':
                return True
    return False
