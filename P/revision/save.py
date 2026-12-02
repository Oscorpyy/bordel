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
        return [""]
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
    print(bridge_finder({0: [1, 2], 1: [0, 2], 2: [0, 1]}))  # Expected: []
    print(bridge_finder({0: [1], 1: [0, 2], 2: [1]}))  # Expected: [(0, 1), (1, 2)]
    print(bridge_finder({0: [1, 2], 1: [0, 2, 3], 2: [0, 1], 3: [1]}))  # Expected: [(1, 3)]
    print(bridge_finder({}))  # Expected: []
    print(bridge_finder({0: [1], 1: [0]}))  # Expected: [(0, 1)]
    print(bridge_finder({0: [1, 2], 1: [0, 2, 3, 4], 2: [0, 1], 3: [1, 4], 4: [1, 3]}))  # Expected: []
    print(bridge_finder({0: [1, 2], 1: [0, 3], 2: [0, 4], 3: [1, 5], 4: [2], 5:[3]}))  # Expected: [(0, 1), (0, 2), (1, 3), (2, 4), (3, 5)]
"""

def pack(strs: list[str]) -> str:
    res = ""
    for i in strs:
        # print(res)
        res += f"{len(i)}#{i}"
    return res

def unpack(s: str) -> list[str]:
    if len(s) == 0:
        return []
    strs = []
    lenght = 0
    start = 0
    end = 0
    i = 0
    while i < len(s):
        nb = ""
        while s[i] != "#":
            nb+=s[i]
            i+=1
        i+=1
        lenght = int(nb)
        start = i
        end = start + lenght
        strs.append(s[start:end])
        i+=lenght
    return strs

"""
    print(pack(['hello', 'world']))
    print(unpack('5#hello5#world'))
    print(unpack(pack([''])))
    print(unpack(pack([])))
    print(unpack(pack("['', 'a', '', 'b', '']")))
    print(pack(['', 'a', '', 'b', '']))
    print(unpack('0#1#a0#1#b0#'))
"""

def task_order(n: int, prereqs: list[list[int]]) -> list[int]:
    if n == 0:
        return []
    res = []
    deps = {}
    for i in range(n):
        deps[i] = []
    for i in prereqs:
        temp = deps[i[0]]
        temp.append(i[1])
        deps[i[0]] = temp
    for k, v in deps.items():
        for i in res:
            if v and i in v:
                v = v.remove(i)
        if not v:
            res.append(k)
            
    return (res)

"""
    print(task_order(2, [[1, 0]]))  # Expected: [0, 1]
    print(task_order(4, [[1, 0], [2, 0], [3, 1], [3, 2]]))  # Expected: [0, 1, 2, 3]
    print(task_order(2, [[0, 1], [1, 0]]))  # Expected: []
    print(task_order(3, []))  # Expected: [0, 1, 2]
"""

def redundant_link(edges: list[list[int]]) -> list[int]:
    master = {}

    def find (x):
        if master[x] != x:
            master[x] = find(master[x])
        return master[x]

    for x, y in edges:
        if x not in master:
            master[x] = x
        if y not in master:
            master[y] = y
        
        rx = find(x)
        ry = find(y)
        if rx == ry:
            return [x, y]
        master[rx] = ry
    return []

"""
    print(redundant_link([[1, 2], [1, 3], [2, 3]]))  # Expected: [2, 3]
    print(redundant_link([[1, 2], [2, 3], [3, 4], [1, 4], [1, 5]]))  # Expected: [1, 4]
    print(redundant_link([[1, 4], [3, 4], [1, 3], [1, 2], [4, 5]]))  # Expected: [1, 3]
"""

def trie_autocomplete(words: list[str], prefix: str) -> list[str]:
    res = set()
    for i in words:
        if i.startswith(prefix):
            res.add(i)
    res = list(res)
    res.sort()
    return res

"""
    print(trie_autocomplete(["apple", "app", "apricot", "banana"], "app"))  # Expected: ["app", "apple"]
    print(trie_autocomplete(["apple", "app", "apricot", "banana"], "ban"))  # Expected: ["banana"]
    print(trie_autocomplete(["hello", "world", "help", "heap"], "he"))  # Expected: ["heap", "hello", "help"]
    print(trie_autocomplete(["test"], "xyz"))  # Expected: []
    print(trie_autocomplete(["cat", "car", "card", "care"], "car"))  # Expected: ["car", "card", "care"]
    print(trie_autocomplete([], "test"))  # Expected: []
    print(trie_autocomplete(["a", "ab", "abc"], ""))  # Expected: ["a", "ab", "abc"]
"""

class UnionFind:
    def __init__(self, n: int):
        self.parent = list(range(n))
        self.size = [1] * n
        self.count = n

    def find(self, x: int) -> int:
        if self.parent[x] != x:
            self.parent[x] = self.find(self.parent[x])
        return (self.parent[x])

    def union(self, x: int, y: int) -> bool:
        root_x = self.find(x)
        root_y = self.find(y)
        if root_x == root_y:
            return False
        # if self.size[root_x] < self.size[root_y]:
            # root_x, root_y = root_y, root_x
        self.parent[root_y] = root_x
        self.size[root_x] += self.size[root_y]
        self.count -= 1
        return True 

    def connected(self, x: int, y: int) -> bool:
        return (self.find(x) == self.find(y))

"""
    uf = UnionFind(5); print(uf.connected(0, 1))  # Expected: False
    uf = UnionFind(5); print(uf.union(0, 1))  # Expected: True
    uf = UnionFind(5); uf.union(0, 1); print(uf.connected(0, 1))  # Expected: True
    uf = UnionFind(5); uf.union(0, 1); uf.union(1, 2); print(uf.connected(0, 2))  # Expected: True
    uf = UnionFind(5); uf.union(0, 1); print(uf.union(0, 1))  # Expected: False
    uf = UnionFind(3); uf.union(0, 1); uf.union(1, 2); uf.find(0) == uf.find(2)  # Expected: True
"""

class _LRUNode:
    def __init__(self, key: int = 0, val: int = 0):
        self.key = key
        self.val = val
        self.prev = None
        self.next = None


class CacheKeeper:
    """Cache LRU (Least Recently Used) de capacité fixe en O(1) moyen.

    Implémenté sans collections.OrderedDict via dictionnaire et
    liste doublement chaînée.
    """

    def __init__(self, capacity: int):
        self.capacity = capacity
        self.cache: dict[int, _LRUNode] = {}
        self.head = _LRUNode()
        self.tail = _LRUNode()
        self.head.next = self.tail
        self.tail.prev = self.head

    def _remove(self, node: _LRUNode) -> None:
        node.prev.next = node.next
        node.next.prev = node.prev

    def _add_to_tail(self, node: _LRUNode) -> None:
        node.prev = self.tail.prev
        node.next = self.tail
        self.tail.prev.next = node
        self.tail.prev = node

    def get(self, key: int) -> int:
        if key not in self.cache:
            return -1
        node = self.cache[key]
        self._remove(node)
        self._add_to_tail(node)
        return node.val

    def put(self, key: int, value: int) -> None:
        if key in self.cache:
            node = self.cache[key]
            node.val = value
            self._remove(node)
            self._add_to_tail(node)
        else:
            if len(self.cache) >= self.capacity:
                lru = self.head.next
                self._remove(lru)
                del self.cache[lru.key]
            new_node = _LRUNode(key, value)
            self.cache[key] = new_node
            self._add_to_tail(new_node)

"""
    c = CacheKeeper(2); c.put(1, 1); c.put(2, 2); print(c.get(1))  # Expected: 1
    c = CacheKeeper(2); c.put(1, 1); c.put(2, 2); c.put(3, 3); print(c.get(1))  # Expected: -1
    c = CacheKeeper(2); c.put(1, 1); c.put(2, 2); c.get(1); c.put(3, 3); print(c.get(2))  # Expected: -1
    c = CacheKeeper(2); c.put(1, 1); c.put(2, 2); c.get(1); c.put(3, 3); print(c.get(1))  # Expected: 1
"""

class MinHeap:
    """Tas binaire minimum (Min-Heap) stocké dans une liste Python.

    Implémenté sans le module heapq.
    """

    def __init__(self):
        self.heap: list[int] = []

    def push(self, val: int) -> None:
        self.heap.append(val)
        self.heap.sort()

    def pop(self) -> int | None:
        if not self.heap:
            return None
        if len(self.heap) == 1:
            return self.heap.pop()
        min_val = self.heap[0]
        self.heap = self.heap[1:]
        return min_val

    def peek(self) -> int | None:
        if self.heap: 
            return self.heap[0]
        else:
            return None

    def size(self) -> int:
        return len(self.heap)

"""
    h = MinHeap(); h.push(5); h.push(3); h.push(8); print(h.peek())  # Expected: 3
    h = MinHeap(); h.push(5); h.push(3); h.push(8); print(h.pop())  # Expected: 3
    h = MinHeap(); h.push(5); h.push(3); h.push(8); h.pop(); print(h.peek())  # Expected: 5
    h = MinHeap(); h.push(5); h.push(3); h.push(8); print(h.size())  # Expected: 3
    h = MinHeap(); print(h.pop())  # Expected: None
"""
