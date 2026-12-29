"""Canonical Boolean functions and byte operations for the cycle model."""

from functools import lru_cache


class Fork(Exception):
    def __init__(self, yes, no):
        self.yes = yes
        self.no = no


class Limit(Exception):
    pass


class BDD:
    """Reduced ordered binary decision diagrams, with 0/1 as terminal IDs."""

    def __init__(self, max_nodes=250_000):
        self.nodes = [None, None]
        self.unique = {}
        self.variables = []
        self.timing = {}
        self.condition = 1
        self.max_nodes = max_nodes
        self.apply = lru_cache(maxsize=250_000)(self.apply)

    def node(self, var, low, high):
        if low == high:
            return low
        key = var, low, high
        if key not in self.unique:
            if len(self.nodes) >= self.max_nodes:
                raise Limit("BDD node limit")
            self.unique[key] = len(self.nodes)
            self.nodes.append(key)
        return self.unique[key]

    def variable(self, name):
        index = len(self.variables)
        self.variables.append(name)
        return self.node(index, 0, 1)

    def apply(self, op, a, b):
        if a > b:
            return self.apply(op, b, a)
        if op == "&":
            if a <= 1 or a == b:
                return b if a else 0
        elif op == "|":
            if a <= 1 or a == b:
                return b if not a or a == b else 1
        elif a == b or a == 0:
            return 0 if a == b else b
        av = self.nodes[a][0] if a > 1 else len(self.variables)
        bv = self.nodes[b][0] if b > 1 else len(self.variables)
        var = min(av, bv)
        al, ah = self.nodes[a][1:] if av == var else (a, a)
        bl, bh = self.nodes[b][1:] if bv == var else (b, b)
        return self.node(var, self.apply(op, al, bl), self.apply(op, ah, bh))

    def invert(self, node):
        return self.apply("^", 1, node)

    def select(self, node):
        if node <= 1:
            return bool(node)
        yes = self.apply("&", self.condition, node)
        no = self.apply("&", self.condition, self.invert(node))
        if yes and no:
            raise Fork(yes, no)
        return bool(yes)

    def witness(self, node):
        if not node:
            raise ValueError("unsatisfiable witness")
        values = [0] * len(self.variables)
        while node > 1:
            index, low, high = self.nodes[node]
            values[index] = int(not low)
            node = low or high
        return values

    def evaluate(self, node, values):
        while node > 1:
            index, low, high = self.nodes[node]
            node = high if values[index] else low
        return node

    def declare_window(self, name, bounds, assignment):
        low, high = bounds
        if not 0 <= low <= high <= 255:
            raise ValueError(f"invalid timing window for {name}")
        nodes = tuple(self.variable(f"{name}[{i}]") for i in range((high - low).bit_length()))
        encoded = word(self, nodes + (0,) * (8 - len(nodes)))
        if assignment is not None:
            encoded = resolved(encoded, assignment)
        self.timing[name] = low, encoded
        domain = 0
        for code in range(high - low + 1):
            domain = self.apply("|", domain, equal(self, encoded, code))
        return domain

    def choose_clock(self, name):
        offset, value = self.timing[name]
        if not isinstance(value, Word):
            return offset + value
        return offset + sum(self.select(node) << index for index, node in enumerate(value.nodes))

    def byte(self, name):
        return Word(self, tuple(self.variable(f"{name}[{i}]") for i in range(8)))


def bits(value):
    if isinstance(value, Word):
        return value.nodes
    return tuple(value >> i & 1 for i in range(8))


def key(value):
    return value.nodes if isinstance(value, Word) else value


def freeze(value):
    if isinstance(value, tuple):
        return tuple(map(freeze, value))
    if isinstance(value, Word):
        return value.nodes
    return value


def resolved(value, assignment):
    if isinstance(value, Word):
        return sum(value.bdd.evaluate(bit, assignment) << i for i, bit in enumerate(value.nodes))
    return value


def word(bdd, nodes):
    if all(bit <= 1 for bit in nodes):
        return sum(bit << i for i, bit in enumerate(nodes))
    return Word(bdd, nodes)


def equal(bdd, left, right):
    if not isinstance(left, Word) and not isinstance(right, Word):
        return int(left == right)
    if key(left) == key(right):
        return 1
    result = 1
    for a, b in zip(bits(left), bits(right)):
        result = bdd.apply("&", result, bdd.invert(bdd.apply("^", a, b)))
    return result


class Word:
    """Eight independent Boolean functions, with the model's byte operators."""

    def __init__(self, bdd, nodes):
        self.bdd = bdd
        self.nodes = nodes

    def __bool__(self):
        return self.bdd.select(self.bdd.invert(equal(self.bdd, self, 0)))

    def __eq__(self, other):
        return self.bdd.select(equal(self.bdd, self, other))

    def operation(self, op, other):
        return word(self.bdd, tuple(self.bdd.apply(op, a, b)
                                    for a, b in zip(self.nodes, bits(other))))

    def __and__(self, other):
        return self.operation("&", other)

    def __or__(self, other):
        return self.operation("|", other)

    def __xor__(self, other):
        return self.operation("^", other)

    __rand__ = __and__
    __ror__ = __or__
    __rxor__ = __xor__

    def __invert__(self):
        return word(self.bdd, tuple(map(self.bdd.invert, self.nodes)))

    def __rshift__(self, amount):
        n = min(8, amount)
        return word(self.bdd, self.nodes[n:] + (0,) * n)

    def __lshift__(self, amount):
        n = min(8, amount)
        return word(self.bdd, (0,) * n + self.nodes[:8 - n])
