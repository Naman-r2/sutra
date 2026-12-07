"""Test-only stand-in for langgraph.graph with the same calls Sutra uses.
It runs nodes in supersteps like LangGraph does. The real app uses LangGraph."""
START, END = "__start__", "__end__"


class StateGraph:
    def __init__(self, schema):
        self.nodes, self.edges, self.joins, self.cond = {}, [], [], {}

    def add_node(self, name, fn): self.nodes[name] = fn

    def add_edge(self, a, b):
        (self.joins if isinstance(a, list) else self.edges).append((a, b))

    def add_conditional_edges(self, src, router, mapping): self.cond[src] = (router, mapping)

    def compile(self): return self

    def stream(self, state, stream_mode="updates"):
        state = dict(state)
        active = [b for a, b in self.edges if a == START]
        waiting = {tuple(a): set() for a, _ in self.joins}
        while active:
            updates = {n: self.nodes[n](dict(state)) for n in active}
            nxt = []
            for n, up in updates.items():
                state.update(up or {})
                yield {n: up}
            for n in updates:
                nxt += [b for a, b in self.edges if a == n and b != END]
                if n in self.cond:
                    router, mapping = self.cond[n]
                    target = mapping[router(state)]
                    if target != END:
                        nxt.append(target)
                for a, b in self.joins:
                    if n in a:
                        waiting[tuple(a)].add(n)
                        if waiting[tuple(a)] == set(a):
                            waiting[tuple(a)] = set()
                            nxt.append(b)
            active = list(dict.fromkeys(nxt))
