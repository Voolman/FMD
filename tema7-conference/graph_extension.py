# -*- coding: utf-8 -*-
"""Расширение Б: граф соавторства и малая модель понятий.

Граф хранится в таблице graph_edges (вершины — участники, рёбра — факты
соавторства в рамках конкретного доклада). Реализованы:
  * поиск пути (достижимости) обходом в ширину;
  * обнаружение цикла обходом в глубину;
  * прямой вывод в модели понятий до неподвижной точки.
"""
from __future__ import annotations

import json
from collections import deque
from pathlib import Path


# ---------------------------------------------------------------------------
# Граф соавторства
# ---------------------------------------------------------------------------
def build_graph(conn) -> int:
    """Строит graph_edges из авторства докладов. Возвращает число рёбер."""
    conn.execute("DELETE FROM graph_edges")
    conn.execute(
        """
        INSERT OR IGNORE INTO graph_edges (src_id, dst_id, talk_id)
        SELECT a.participant_id, b.participant_id, a.talk_id
        FROM talk_authors a
        JOIN talk_authors b
          ON b.talk_id = a.talk_id AND a.participant_id < b.participant_id
        """
    )
    conn.commit()
    return conn.execute("SELECT COUNT(*) FROM graph_edges").fetchone()[0]


def load_adjacency(conn) -> dict[int, set[int]]:
    """Читает неориентированный граф из таблицы в словарь смежности."""
    adj: dict[int, set[int]] = {}
    for src, dst in conn.execute("SELECT src_id, dst_id FROM graph_edges"):
        adj.setdefault(src, set()).add(dst)
        adj.setdefault(dst, set()).add(src)
    return adj


def shortest_path(adj: dict[int, set[int]], start: int, goal: int) -> list[int] | None:
    """Кратчайший путь в ширину. None, если вершина недостижима."""
    if start not in adj or goal not in adj:
        return None
    prev = {start: None}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        if node == goal:
            path = []
            while node is not None:
                path.append(node)
                node = prev[node]
            return path[::-1]
        for neighbor in sorted(adj[node]):
            if neighbor not in prev:
                prev[neighbor] = node
                queue.append(neighbor)
    return None


def find_cycle(adj: dict[int, set[int]]) -> list[int] | None:
    """Находит один цикл в неориентированном графе (DFS).

    Возвращает список вершин цикла, замкнутый на первую вершину,
    либо None, если циклов нет.
    """
    color: dict[int, int] = {}  # 0/отсутствие — белая, 1 — серая, 2 — чёрная
    parent: dict[int, int | None] = {}

    def dfs(u: int) -> list[int] | None:
        color[u] = 1
        for v in sorted(adj[u]):
            if color.get(v, 0) == 0:
                parent[v] = u
                found = dfs(v)
                if found:
                    return found
            elif v != parent.get(u) and color.get(v, 0) == 1:
                # обратное ребро v-u: собираем цикл от v вверх до u
                nodes = [u]
                x = u
                while x != v:
                    x = parent[x]
                    nodes.append(x)
                nodes.reverse()
                nodes.append(v)
                return nodes
        color[u] = 2
        return None

    for node in sorted(adj):
        if color.get(node, 0) == 0:
            parent[node] = None
            found = dfs(node)
            if found:
                return found
    return None


def graph_summary(conn, names: dict[int, str]) -> dict:
    """Сводка по графу: компоненты связности, пример пути, пример цикла."""
    adj = load_adjacency(conn)
    components: list[list[int]] = []
    unseen = set(adj)
    while unseen:
        start = min(unseen)
        component, queue = [], deque([start])
        seen = {start}
        while queue:
            node = queue.popleft()
            component.append(node)
            for neighbor in adj[node]:
                if neighbor not in seen:
                    seen.add(neighbor)
                    queue.append(neighbor)
        unseen -= seen
        components.append(sorted(component))

    path_example = None
    if components and len(components[0]) > 1:
        a, b = components[0][0], components[0][-1]
        path_example = {
            "from": {"id": a, "name": names.get(a, f"участник {a}")},
            "to": {"id": b, "name": names.get(b, f"участник {b}")},
            "path_ids": shortest_path(adj, a, b),
        }
    cycle = find_cycle(adj)
    return {
        "vertices": len(adj),
        "edges": sum(len(v) for v in adj.values()) // 2,
        "components": components,
        "path_example": path_example,
        "cycle": cycle,
    }


# ---------------------------------------------------------------------------
# Малая модель понятий: тройки и явные правила
# ---------------------------------------------------------------------------
def load_ontology(path: Path) -> dict:
    """Читает описание понятий из JSON."""
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _match(pattern: list[str], fact: list[str], binding: dict[str, str]) -> dict[str, str] | None:
    """Сопоставляет шаблон правила с фактом, расширяя связывание переменных."""
    new_binding = dict(binding)
    for pat_term, fact_term in zip(pattern, fact):
        if pat_term.startswith("?"):
            var = pat_term
            if var in new_binding and new_binding[var] != fact_term:
                return None
            new_binding[var] = fact_term
        elif pat_term != fact_term:
            return None
    return new_binding


def _instantiate(template: list[str], binding: dict[str, str]) -> tuple[str, ...]:
    """Подставляет значения переменных в шаблон выводимого факта."""
    return tuple(binding.get(term, term) if term.startswith("?") else term for term in template)


def apply_rules(triples, rules, max_iterations: int = 100) -> dict:
    """Прямой вывод правил до неподвижной точки.

    Возвращает исходные и выведенные факты, а также историю выводов:
    (правило, новые факты). Отсутствие факта не считается его отрицанием
    (открытый мир): множество фактов только пополняется.
    """
    facts = {tuple(t) for t in triples}
    derived: list[tuple[tuple, str]] = []
    history = []
    for _ in range(max_iterations):
        added_this_round = []
        for rule in rules:
            name = rule.get("name", "?")
            added_by_rule = []
            for fact in list(facts):
                binding = _match(rule["if"][0], list(fact), {})
                if binding is None:
                    continue
                bindings = [binding]
                for condition in rule["if"][1:]:
                    next_bindings = []
                    for b in bindings:
                        for candidate in facts:
                            nb = _match(condition, list(candidate), b)
                            if nb is not None:
                                next_bindings.append(nb)
                    bindings = next_bindings
                for b in bindings:
                    for template in rule["then"]:
                        new_fact = _instantiate(template, b)
                        if new_fact not in facts and new_fact not in added_this_round:
                            added_this_round.append(new_fact)
                            added_by_rule.append(new_fact)
                            derived.append((new_fact, name))
            if added_by_rule:
                history.append((name, added_by_rule))
        if not added_this_round:
            break
        facts.update(added_this_round)
    return {"facts": facts, "derived": derived, "history": history}
