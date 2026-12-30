def count_occurrence(items):

    result = {}
    for item in items:
        result[item] = result.get(item, 0) + 1
    return result



items = ["apple", "banana", "apple", "orange", "banana", "apple"]


print(count_occurrence(items))
