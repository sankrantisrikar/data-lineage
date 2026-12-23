from lineage.graph import FILTER, VALUE, Edge, Graph, Node

A, B, C, D = (Node("t", name) for name in "abcd")


def test_a_path_is_as_strong_as_its_weakest_edge():
    graph = Graph([Edge(A, B, VALUE), Edge(B, C, FILTER), Edge(C, D, VALUE)])
    assert graph.upstream(D) == {C: VALUE, B: FILTER, A: FILTER}
    assert graph.downstream(A) == {B: VALUE, C: FILTER, D: FILTER}


def test_the_best_path_wins():
    graph = Graph([Edge(A, D, FILTER), Edge(A, B, VALUE), Edge(B, D, VALUE)])
    assert graph.upstream(D) == {A: VALUE, B: VALUE}


def test_cycles_end():
    """`HAVING total > 1` makes one: the rows depend on the output, and the output on the rows."""
    graph = Graph([Edge(A, B, VALUE), Edge(B, C, FILTER), Edge(C, B, FILTER)])
    assert graph.upstream(B) == {A: VALUE, C: FILTER}


def test_up_and_down_agree():
    graph = Graph([Edge(A, B, VALUE), Edge(A, C, FILTER), Edge(B, D, VALUE), Edge(C, D, VALUE)])
    for low in (A, B, C, D):
        for high, kind in graph.downstream(low).items():
            assert graph.upstream(high)[low] == kind


def test_path_edges_leave_out_other_branches():
    used, unused = Edge(A, B, VALUE), Edge(A, C, VALUE)
    assert Graph([used, unused]).path_edges(B) == [used]
