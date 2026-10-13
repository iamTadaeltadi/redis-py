import random

MAX_LEVEL = 32
PROBABILITY = 0.25


class Node:
    __slots__ = ("score", "member", "backward", "forward", "span")

    def __init__(self, score, member, height):
        self.score = score
        self.member = member
        self.backward = None
        self.forward = [None] * height
        self.span = [0] * height


def _less(score_a, member_a, score_b, member_b):
    if score_a != score_b:
        return score_a < score_b
    return member_a < member_b


class SkipList:
    def __init__(self, rng=None):
        self._rng = rng or random.Random()
        self._header = Node(0.0, b"", MAX_LEVEL)
        self._tail = None
        self._level = 1
        self._length = 0
        self._nodes = {}

    def __len__(self):
        return self._length

    def __iter__(self):
        node = self._header.forward[0]
        while node is not None:
            yield node.member, node.score
            node = node.forward[0]

    def _random_level(self):
        level = 1
        while level < MAX_LEVEL and self._rng.random() < PROBABILITY:
            level += 1
        return level

    def score(self, member):
        node = self._nodes.get(member)
        return None if node is None else node.score

    def insert(self, score, member):
        existing = self._nodes.get(member)
        if existing is not None:
            if existing.score == score:
                return False
            self.delete(member)
        height = self._random_level()
        update = [None] * MAX_LEVEL
        rank = [0] * MAX_LEVEL
        current = self._header
        for level in range(self._level - 1, -1, -1):
            rank[level] = 0 if level == self._level - 1 else rank[level + 1]
            following = current.forward[level]
            while following is not None and _less(
                following.score, following.member, score, member
            ):
                rank[level] += current.span[level]
                current = following
                following = current.forward[level]
            update[level] = current
        if height > self._level:
            for level in range(self._level, height):
                rank[level] = 0
                update[level] = self._header
                self._header.span[level] = self._length
            self._level = height
        node = Node(score, member, height)
        for level in range(height):
            node.forward[level] = update[level].forward[level]
            node.span[level] = update[level].span[level] - (rank[0] - rank[level])
            update[level].forward[level] = node
            update[level].span[level] = (rank[0] - rank[level]) + 1
        for level in range(height, self._level):
            update[level].span[level] += 1
        node.backward = None if update[0] is self._header else update[0]
        if node.forward[0] is not None:
            node.forward[0].backward = node
        else:
            self._tail = node
        self._nodes[member] = node
        self._length += 1
        return existing is None

    def delete(self, member):
        target = self._nodes.get(member)
        if target is None:
            return False
        update = [None] * self._level
        current = self._header
        for level in range(self._level - 1, -1, -1):
            following = current.forward[level]
            while following is not None and _less(
                following.score, following.member, target.score, target.member
            ):
                current = following
                following = current.forward[level]
            update[level] = current
        for level in range(self._level):
            if update[level].forward[level] is target:
                update[level].span[level] += target.span[level] - 1
                update[level].forward[level] = target.forward[level]
            else:
                update[level].span[level] -= 1
        if target.forward[0] is not None:
            target.forward[0].backward = target.backward
        else:
            self._tail = target.backward
        del self._nodes[member]
        self._length -= 1
        while self._level > 1 and self._header.forward[self._level - 1] is None:
            self._level -= 1
        return True


class SortedSet:
    type_name = "zset"

    def __init__(self):
        self.list = SkipList()

    def __len__(self):
        return len(self.list)

    def clone(self):
        copy = SortedSet()
        for member, score in self.list:
            copy.list.insert(score, member)
        return copy
