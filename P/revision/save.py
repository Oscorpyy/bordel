class PrefixDictionary:
    def __init__(self):
        self.dct = {}

    def insert(self, word: str) -> None:
        self.dct[len(self.dct.values()) + 1] = word

    def search(self, word: str) -> bool:
        found = False
        for words in self.dct.values():
            if words == word:
                found = True
        return found

    def starts_with(self, prefix: str) -> bool:
        found = False
        for words in self.dct.values():
            if prefix in words:
                found = True
        return found


"""
    d = PrefixDictionary(); d.insert("apple"); 
    print(d.search("apple"))
    print(d.search("app"))
    print(d.starts_with("app"))
    d.insert("app")
    print(d.search("app"))
"""


def bridge_finder(graph: dict[int, list[int]]) -> list[tuple[int, int]]:
    if not graph:
        return []
    i = 0
    dct = {}
    res = set()
    for key, value in graph.items():
        dct[key] = value
    while i < 100 or not dct:
        i +=1
        for key, value in graph.items():
            if dct[key] and len(dct[key]) == 1:
                x = max(key, value[0])
                y = min(key, value[0])
                res.add((y, x))
                for k, v in dct.items():
                    if key in v and key in dct:
                        v.remove(key)
                    dct[k]=v
    res = list(res)
    res.sort()
    return res

"""
# print(bridge_finder({0: [1, 2], 1: [0, 2], 2: [0, 1]}))  # Expected: []
# print(bridge_finder({0: [1], 1: [0, 2], 2: [1]}))  # Expected: [(0, 1), (1, 2)]
# print(bridge_finder({0: [1, 2], 1: [0, 2, 3], 2: [0, 1], 3: [1]}))  # Expected: [(1, 3)]
# print(bridge_finder({}))  # Expected: []
# print(bridge_finder({0: [1], 1: [0]}))  # Expected: [(0, 1)]
# print(bridge_finder({0: [1, 2], 1: [0, 2, 3, 4], 2: [0, 1], 3: [1, 4], 4: [1, 3]}))  # Expected: []
# print(bridge_finder({0: [1, 2], 1: [0, 3], 2: [0, 4], 3: [1, 5], 4: [2], 5:[3]}))  # Expected: [(0, 1), (0, 2), (1, 3), (2, 4), (3, 5)]
"""
