"""在带下界与上界的弧上判定循环流是否可行。"""

from collections import deque

class _Arc:
    __slots__ = ('to','rev','cap')
    def __init__(self,to,rev,cap):
        self.to, self.rev, self.cap = to, rev, cap

def _connect(graph,left,right,capacity):
    graph[left].append(_Arc(right,len(graph[right]),capacity))
    graph[right].append(_Arc(left,len(graph[left])-1,0))

def _augment(graph,source,sink):
    parents = [None] * len(graph)
    parents[source] = (source,-1)
    queue = deque([source])
    while queue and parents[sink] is None:
        node = queue.popleft()
        for index,arc in enumerate(graph[node]):
            if arc.cap > 0 and parents[arc.to] is None:
                parents[arc.to] = (node,index)
                queue.append(arc.to)
    if parents[sink] is None:
        return 0
    pushed = 1 << 60
    node = sink
    while node != source:
        previous,index = parents[node]
        pushed = min(pushed,graph[previous][index].cap)
        node = previous
    node = sink
    while node != source:
        previous,index = parents[node]
        arc = graph[previous][index]
        arc.cap -= pushed
        graph[arc.to][arc.rev].cap += pushed
        node = previous
    return pushed

def _maxflow(graph,source,sink):
    total = 0
    while (pushed := _augment(graph,source,sink)):
        total += pushed
    return total

def circulation(nodes,arcs):
    """判断弧集合是否存在满足下界、上界及节点守恒的流量。

    弧以 (起点,终点,下界,上界) 四元组给出，端点须为 0 到 nodes-1 的整数。
    """
    if type(nodes) is not int or nodes < 1:
        raise ValueError('invalid circulation size')
    arcs = tuple(arcs)
    graph = [[] for _ in range(nodes + 2)]
    balance = [0] * nodes
    for arc in arcs:
        if len(arc) != 4:
            raise ValueError('expected flow arcs of (left,right,low,high)')
        left,right,low,high = arc
        if (type(left) is not int or type(right) is not int or type(low) is not int or type(high) is not int
                or not 0 <= left < nodes or not 0 <= right < nodes or left == right or not 0 <= low <= high):
            raise ValueError('invalid flow arc')
        _connect(graph,left,right,high-low)
        balance[left] -= low
        balance[right] += low
    source,sink = nodes, nodes + 1
    needed = 0
    for node,demand in enumerate(balance):
        if demand > 0:
            _connect(graph,source,node,demand)
            needed += demand
        elif demand < 0:
            _connect(graph,node,sink,-demand)
    return _maxflow(graph,source,sink) == needed
