from __future__ import annotations

from _pytest.nodeid import coerce_node_id
from _pytest.reports import TestReport
import pytest


class TestNodeId:
    # -- Construction and __str__ --

    def test_str_root(self) -> None:
        assert str(pytest.NodeId(path="")) == ""

    def test_str_path_only(self) -> None:
        assert str(pytest.NodeId(path="a/b/test_c.py")) == "a/b/test_c.py"

    def test_str_with_names(self) -> None:
        node_id = pytest.NodeId(path="a/test_b.py", names=("TestC", "test_d"))
        assert str(node_id) == "a/test_b.py::TestC::test_d"

    def test_str_with_params(self) -> None:
        node_id = pytest.NodeId(path="a/test_b.py", names=("test_c",), params="1-x")
        assert str(node_id) == "a/test_b.py::test_c[1-x]"

    def test_str_missing_str_cache(self) -> None:
        """
        Simulate Python 3.10.0 (https://github.com/python/cpython/issues/88815):
        slotted dataclass fields with init=False and a default are never set,
        so _str_cache may be missing entirely (#15337).

        This test can be removed and the related code in NodeId.__str__ can be cleaned up once we
        drop Python 3.10 support.
        """
        node_id = pytest.NodeId(path="a/test_b.py", names=("test_c",))
        # Ensure the attribute exists first so the deletion works on every
        # interpreter version (on 3.10.0 it is never set in the first place).
        object.__setattr__(node_id, "_str_cache", None)
        object.__delattr__(node_id, "_str_cache")
        assert str(node_id) == "a/test_b.py::test_c"
        # The cache must be repopulated by the first __str__ call.
        assert node_id._str_cache == "a/test_b.py::test_c"

    # -- child() and leaf() --

    def test_child(self) -> None:
        parent = pytest.NodeId(path="a/test_b.py")
        child = parent.child("TestC")
        assert child == pytest.NodeId(path="a/test_b.py", names=("TestC",))
        grandchild = child.child("test_d")
        assert grandchild == pytest.NodeId(
            path="a/test_b.py", names=("TestC", "test_d")
        )

    def test_with_params_no_params(self) -> None:
        parent = pytest.NodeId(path="a/test_b.py")
        item = parent.child("test_c").with_params(None)
        assert isinstance(item, pytest.NodeId)
        assert item.params is None
        assert str(item) == "a/test_b.py::test_c"

    def test_with_params(self) -> None:
        parent = pytest.NodeId(path="a/test_b.py")
        item = parent.child("test_c").with_params("1")
        assert item.params == "1"
        assert str(item) == "a/test_b.py::test_c[1]"

    def test_child_raises_on_parameterised_id(self) -> None:
        """Cannot build further tree structure on a node that already has
        params (i.e., a leaf item)."""
        leaf = pytest.NodeId(path="a/test_b.py", names=("test_c",), params="x")
        with pytest.raises(ValueError, match=r"\.child\(\)"):
            leaf.child("more")

    def test_with_params_raises_on_parameterised_id(self) -> None:
        """Cannot attach params to a node that is already parameterised."""
        leaf = pytest.NodeId(path="a/test_b.py", names=("test_c",), params="x")
        with pytest.raises(ValueError, match=r"\.with_params\(\)"):
            leaf.with_params(None)

    # -- Equality and hashing --

    def test_eq_and_hash(self) -> None:
        a = pytest.NodeId(path="a/test_b.py", names=("TestC",))
        b = pytest.NodeId(path="a/test_b.py", names=("TestC",))
        c = pytest.NodeId(path="a/test_b.py", names=("TestD",))
        assert a == b
        assert hash(a) == hash(b)
        assert a != c
        assert {a: 1}[b] == 1
        assert {a, b, c} == {a, c}

    def test_params_affects_equality(self) -> None:
        no_params = pytest.NodeId(path="a/test_b.py", names=("test_c",))
        with_params = pytest.NodeId(path="a/test_b.py", names=("test_c",), params="1")
        assert no_params != with_params

    # -- parse() --

    def test_parse_root(self) -> None:
        node_id = pytest.NodeId.parse("")
        assert node_id == pytest.NodeId(path="")
        assert str(node_id) == ""

    def test_parse_path_only(self) -> None:
        node_id = pytest.NodeId.parse("a/b/test_c.py")
        assert node_id == pytest.NodeId(path="a/b/test_c.py")
        assert node_id.names == ()
        assert node_id.params is None

    def test_parse_with_names(self) -> None:
        node_id = pytest.NodeId.parse("a/test_b.py::TestC::test_d")
        assert node_id == pytest.NodeId(path="a/test_b.py", names=("TestC", "test_d"))
        assert node_id.params is None

    def test_parse_names_and_params(self) -> None:
        node_id = pytest.NodeId.parse("a/test_b.py::test_c[1-x]")
        assert node_id.names == ("test_c",)
        assert node_id.params == "1-x"
        assert node_id.rest == "test_c[1-x]"

    def test_parse_params_boundary_not_inferred(self) -> None:
        """The '-' inside params is used both to join sub-ids within one
        parametrize() call and to join separate stacked calls, so the
        internal call-boundary structure cannot be recovered.  params is
        therefore a single opaque string, not decomposed further."""
        node_id = pytest.NodeId.parse("a/test_b.py::test_c[a-b-c]")
        assert node_id.params == "a-b-c"

    def test_parse_double_colon_inside_params(self) -> None:
        """A '::' inside the [params] bracket must NOT be mistaken for a
        name separator (issue #469, e.g. a param value 'double::colon')."""
        node_id = pytest.NodeId.parse("a/test_b.py::test_func[double::colon]")
        assert node_id.names == ("test_func",)
        assert node_id.params == "double::colon"
        assert str(node_id) == "a/test_b.py::test_func[double::colon]"

    def test_parse_empty_params(self) -> None:
        node_id = pytest.NodeId.parse("a/test_b.py::test_c[]")
        assert node_id.names == ("test_c",)
        assert node_id.params == ""

    def test_parse_rest_none_vs_empty_string(self) -> None:
        """None means no '::' was present at all, distinct from '' after a
        trailing '::' -- both must round-trip losslessly."""
        no_sep = pytest.NodeId.parse("a/test_b.py")
        trailing_sep = pytest.NodeId.parse("a/test_b.py::")
        assert no_sep.rest is None
        assert trailing_sep.rest == ""
        assert str(no_sep) == "a/test_b.py"
        assert str(trailing_sep) == "a/test_b.py::"
        assert no_sep != trailing_sep

    @pytest.mark.parametrize(
        "s",
        [
            "",
            "a/test_b.py",
            "a/test_b.py::",
            "a/test_b.py::TestC",
            "a/test_b.py::TestC::test_d",
            "a/test_b.py::test_c[1-x]",
            "a/test_b.py::test_func[double::colon]",
            "a/test_b.py::TestC::test_d[a-b]",
        ],
    )
    def test_parse_round_trip_matches_original_string(self, s: str) -> None:
        assert str(pytest.NodeId.parse(s)) == s


class TestCoerceNodeId:
    def test_from_str(self) -> None:
        node_id = coerce_node_id("a/test_b.py::test_c")
        assert isinstance(node_id, pytest.NodeId)
        assert node_id == pytest.NodeId(path="a/test_b.py", names=("test_c",))

    def test_from_node_id_returns_same_object(self) -> None:
        node_id = pytest.NodeId(path="a/test_b.py", names=("test_c",))
        assert coerce_node_id(node_id) is node_id


class TestWithNodeIdSetter:
    def test_nodeid_setter_builds_node_id(self) -> None:
        report = TestReport(
            nodeid="a/test_b.py::test_c",
            location=("a/test_b.py", 0, "test_c"),
            keywords={},
            outcome="passed",
            longrepr=None,
            when="call",
        )
        report.nodeid = "a/test_b.py::test_d"
        assert report.id == pytest.NodeId(path="a/test_b.py", names=("test_d",))
        assert report.nodeid == "a/test_b.py::test_d"


def test_node_id_on_items_and_reports(pytester: pytest.Pytester) -> None:
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.parametrize("x", [1])
        def test_a(x):
            pass
        """
    )
    items, _ = pytester.inline_genitems()
    (item,) = items
    assert isinstance(item.id, pytest.NodeId)
    assert str(item.id) == item.nodeid
    assert item.id == pytest.NodeId(
        path="test_node_id_on_items_and_reports.py", names=("test_a",), params="1"
    )
    assert item.parent is not None
    assert item.parent.id == pytest.NodeId(path="test_node_id_on_items_and_reports.py")
