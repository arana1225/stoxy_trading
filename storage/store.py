# placeholder key-value store (swap for Redis/PG later)
class KVStore:
    def __init__(self):
        self._m = {}

    def set(self, k, v): self._m[k]=v
    def get(self, k, d=None): return self._m.get(k, d)
    def delete(self, k): self._m.pop(k, None)
