"""Parse and validate the approved cell-quality rule expressions."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd

if TYPE_CHECKING:
    from .policy_evidence import EvalContext
from typing import Sequence

LAT_BAND_VALUES = list(range(-90, 90, 10))


DEPTH_BINS = [0, 200, 500, 2000, 4000, 6000, 11500]


DEPTH_BIN_LEFT_EDGES = DEPTH_BINS[:-1]


ALLOWED_TIERS = {
    "high_confidence",
    "medium_confidence",
    "low_confidence",
    "review_or_sensitivity_only",
}


CELL_REF_NAMES = {
    "n_track_cells",
    "n_unique_triples_total",
    "n_points_pass_total",
    "duplicate_ratio_cell",
    "manual_review_any",
    "lat_band_10deg",
    "depth_bin",
    "branch",
    "in_cross_pair",
    "n_cross_branch_overlap",
}


SLICE_KEYS = {"within_branch", "cross_branch", "within_or_cross", "mb_vs_mrar", "mb_vs_sb", "mrar_vs_sb"}


SLICE_FIELDS = {
    "abs_residual_p95",
    "abs_residual_p99",
    "within_branch_abs_residual_p95",
    "cross_branch_abs_residual_p95",
    "cross_branch_abs_residual_max_p95",
    "cross_branch_abs_residual_p99",
    "rmse",
}


def first_sentence(text: str) -> str:
    text = "" if pd.isna(text) else str(text).strip()
    if not text:
        return ""
    match = re.search(r"(?<=[.!?。！？])\s+", text)
    return text[: match.start()].strip() if match else text


def safe_bool_series(series: pd.Series, index: pd.Index) -> pd.Series:
    if not isinstance(series, pd.Series):
        return pd.Series(bool(series), index=index, dtype=bool)
    return series.reindex(index).fillna(False).astype(bool)


def parse_exact_membership_filter(
    filter_text: str,
    allowed_values: Sequence[int],
    *,
    upper_inclusive: bool = True,
) -> set[int] | None:
    """Parse exact left-edge membership filters.

    Returns None for "*" (all values). For ranges, only exact members of
    `allowed_values` inside the interval are returned; range endpoints
    that are not valid bin/band left edges do not create synthetic members.

    The lat-band and depth-bin filters in the semantic lock (§1.2) use
    asymmetric interval conventions:

    * Lat-band ranges are closed on band labels: ``"-70..-50"`` →
      ``{-70, -60, -50}`` (3 bands). Use ``upper_inclusive=True``.
    * Depth-bin ranges are half-open on bin-left-edges: ``"0..200"`` →
      ``{0}`` (only the bin ``[0, 200)``), ``"500..6000"`` →
      ``{500, 2000, 4000}`` (3 bins). Use ``upper_inclusive=False``.
    """
    text = str(filter_text).strip()
    if text == "*" or text == "":
        return None
    allowed = [int(v) for v in allowed_values]
    selected: set[int] = set()
    for part in text.split(","):
        token = part.strip()
        if not token:
            continue
        if ".." in token:
            lo_s, hi_s = token.split("..", 1)
            lo = int(float(lo_s))
            hi = int(float(hi_s))
            if upper_inclusive:
                selected.update(v for v in allowed if lo <= v <= hi)
            else:
                selected.update(v for v in allowed if lo <= v < hi)
        else:
            val = int(float(token))
            if val in allowed:
                selected.add(val)
    return selected


@dataclass(frozen=True)
class Token:
    kind: str
    value: object


TOKEN_RE = re.compile(
    r"\s*(?:(?P<NUMBER>-?\d+(?:\.\d+)?)|(?P<STRING>'[^']*'|\"[^\"]*\")|"
    r"(?P<OP>>=|<=|==|<|>)|(?P<RANGE>\.\.)|(?P<LPAREN>\()|(?P<RPAREN>\))|"
    r"(?P<LBRACK>\[)|(?P<RBRACK>\])|(?P<COMMA>,)|(?P<IDENT>[A-Za-z_][A-Za-z0-9_.]*))"
)


def tokenize(expr: str) -> list[Token]:
    tokens: list[Token] = []
    pos = 0
    while pos < len(expr):
        match = TOKEN_RE.match(expr, pos)
        if not match:
            raise ValueError(f"cannot tokenize condition near: {expr[pos:pos+40]!r}")
        pos = match.end()
        kind = match.lastgroup
        raw = match.group(kind) if kind else ""
        if kind == "NUMBER":
            value: object = float(raw) if "." in raw else int(raw)
            tokens.append(Token("NUMBER", value))
        elif kind == "STRING":
            tokens.append(Token("STRING", raw[1:-1]))
        elif kind == "IDENT":
            upper = raw.upper()
            if upper in {"AND", "OR", "NOT", "IN", "TRUE", "FALSE"}:
                tokens.append(Token(upper, upper))
            else:
                tokens.append(Token("IDENT", raw))
        elif kind:
            tokens.append(Token(kind, raw))
    tokens.append(Token("EOF", ""))
    return tokens


class ExprNode:
    def eval(self, df: pd.DataFrame, ctx: "EvalContext") -> pd.Series:
        raise NotImplementedError


class ValueNode:
    def value(self, df: pd.DataFrame, ctx: "EvalContext") -> object:
        raise NotImplementedError


@dataclass(frozen=True)
class Literal(ValueNode):
    raw: object

    def value(self, df: pd.DataFrame, ctx: "EvalContext") -> object:
        return self.raw


@dataclass(frozen=True)
class Ref(ValueNode):
    name: str

    def value(self, df: pd.DataFrame, ctx: "EvalContext") -> object:
        if self.name in CELL_REF_NAMES:
            if self.name not in df.columns:
                raise ValueError(f"condition references missing cell column {self.name!r}")
            return df[self.name]
        if self.name.startswith("slice."):
            parts = self.name.split(".")
            if len(parts) != 3 or parts[1] not in SLICE_KEYS or parts[2] not in SLICE_FIELDS:
                raise ValueError(f"invalid slice reference {self.name!r}")
            return ctx.lookup_slice(parts[1], parts[2])
        raise ValueError(f"condition references unsupported identifier {self.name!r}")


@dataclass(frozen=True)
class Compare(ExprNode):
    left: ValueNode
    op: str
    right: ValueNode

    def eval(self, df: pd.DataFrame, ctx: "EvalContext") -> pd.Series:
        left_val = self.left.value(df, ctx)
        right_val = self.right.value(df, ctx)
        index = df.index

        # Special membership-style equality for the pipe-delimited pair-label
        # sidecar: `in_cross_pair == 'mb_vs_mrar'` means "the cell appears in
        # that pair", not literal string equality against the whole list.
        if isinstance(self.left, Ref) and self.left.name == "in_cross_pair" and isinstance(right_val, str) and self.op == "==":
            return pd.Series(left_val, index=index).fillna("").astype(str).str.split("|").apply(lambda vals: right_val in vals)
        if isinstance(self.right, Ref) and self.right.name == "in_cross_pair" and isinstance(left_val, str) and self.op == "==":
            return pd.Series(right_val, index=index).fillna("").astype(str).str.split("|").apply(lambda vals: left_val in vals)

        if not isinstance(left_val, pd.Series):
            left_val = pd.Series(left_val, index=index)
        if not isinstance(right_val, pd.Series):
            right_val = pd.Series(right_val, index=index)
        left_val = left_val.reindex(index)
        right_val = right_val.reindex(index)

        if self.op == ">=":
            out = left_val >= right_val
        elif self.op == "<=":
            out = left_val <= right_val
        elif self.op == "==":
            out = left_val == right_val
        elif self.op == "<":
            out = left_val < right_val
        elif self.op == ">":
            out = left_val > right_val
        else:
            raise ValueError(f"unsupported comparison op {self.op!r}")
        return out.fillna(False).astype(bool)


@dataclass(frozen=True)
class InSet(ExprNode):
    left: ValueNode
    values: tuple[object, ...]

    def eval(self, df: pd.DataFrame, ctx: "EvalContext") -> pd.Series:
        left_val = self.left.value(df, ctx)
        if not isinstance(left_val, pd.Series):
            left_val = pd.Series(left_val, index=df.index)
        return left_val.reindex(df.index).isin(list(self.values)).fillna(False).astype(bool)


@dataclass(frozen=True)
class And(ExprNode):
    left: ExprNode
    right: ExprNode

    def eval(self, df: pd.DataFrame, ctx: "EvalContext") -> pd.Series:
        return safe_bool_series(self.left.eval(df, ctx), df.index) & safe_bool_series(self.right.eval(df, ctx), df.index)


@dataclass(frozen=True)
class Or(ExprNode):
    left: ExprNode
    right: ExprNode

    def eval(self, df: pd.DataFrame, ctx: "EvalContext") -> pd.Series:
        return safe_bool_series(self.left.eval(df, ctx), df.index) | safe_bool_series(self.right.eval(df, ctx), df.index)


@dataclass(frozen=True)
class Not(ExprNode):
    node: ExprNode

    def eval(self, df: pd.DataFrame, ctx: "EvalContext") -> pd.Series:
        return ~safe_bool_series(self.node.eval(df, ctx), df.index)


class Parser:
    def __init__(self, tokens: list[Token]):
        self.tokens = tokens
        self.pos = 0

    def current(self) -> Token:
        return self.tokens[self.pos]

    def accept(self, kind: str) -> Token | None:
        if self.current().kind == kind:
            tok = self.current()
            self.pos += 1
            return tok
        return None

    def expect(self, kind: str) -> Token:
        tok = self.accept(kind)
        if tok is None:
            raise ValueError(f"expected {kind}, got {self.current().kind} ({self.current().value!r})")
        return tok

    def parse(self) -> ExprNode:
        node = self.parse_or()
        self.expect("EOF")
        return node

    def parse_or(self) -> ExprNode:
        node = self.parse_and()
        while self.accept("OR"):
            node = Or(node, self.parse_and())
        return node

    def parse_and(self) -> ExprNode:
        node = self.parse_not()
        while self.accept("AND"):
            node = And(node, self.parse_not())
        return node

    def parse_not(self) -> ExprNode:
        if self.accept("NOT"):
            return Not(self.parse_not())
        return self.parse_atom()

    def parse_atom(self) -> ExprNode:
        if self.accept("LPAREN"):
            node = self.parse_or()
            self.expect("RPAREN")
            return node
        left = self.parse_value()
        if self.accept("IN"):
            values = self.parse_in_values()
            return InSet(left, tuple(values))
        op = self.expect("OP").value
        right = self.parse_value()
        return Compare(left, str(op), right)

    def parse_in_values(self) -> list[object]:
        self.expect("LBRACK")
        first = self.parse_value()
        if self.accept("RANGE"):
            second = self.parse_value()
            self.expect("RBRACK")
            lo = first.raw if isinstance(first, Literal) else None
            hi = second.raw if isinstance(second, Literal) else None
            if not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)):
                raise ValueError("range values inside IN must be numeric literals")
            return list(range(int(lo), int(hi) + 1))
        values = [first.raw if isinstance(first, Literal) else _literal_from_ref_for_set(first)]
        while self.accept("COMMA"):
            value = self.parse_value()
            values.append(value.raw if isinstance(value, Literal) else _literal_from_ref_for_set(value))
        self.expect("RBRACK")
        return values

    def parse_value(self) -> ValueNode:
        tok = self.current()
        if tok.kind in {"NUMBER", "STRING"}:
            self.pos += 1
            return Literal(tok.value)
        if tok.kind == "TRUE":
            self.pos += 1
            return Literal(True)
        if tok.kind == "FALSE":
            self.pos += 1
            return Literal(False)
        if tok.kind == "IDENT":
            self.pos += 1
            return Ref(str(tok.value))
        raise ValueError(f"expected value, got {tok.kind} ({tok.value!r})")


def _literal_from_ref_for_set(value: ValueNode) -> object:
    # The locked grammar does not need cell refs in set literals; this helper
    # keeps failures explicit instead of silently treating refs as strings.
    raise ValueError(f"non-literal set member is unsupported: {value!r}")


def parse_condition(expr: str) -> ExprNode:
    return Parser(tokenize(expr)).parse()


@dataclass(frozen=True)
class Rule:
    rule_id: str
    candidate_tier: str
    applies_to_branch: str
    lat_filter: set[int] | None
    depth_filter: set[int] | None
    recommended_weight: float
    exclude_from_primary: bool
    notes: str
    priority: int | None
    applies_as: str
    condition_canonical: str
    slice_lookup_table: str
    ast: ExprNode

    @property
    def description(self) -> str:
        return first_sentence(self.notes)


def parse_bool(value: object) -> bool:
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "y"}:
        return True
    if text in {"false", "0", "no", "n", ""}:
        return False
    raise ValueError(f"cannot parse bool value {value!r}")


def load_rules(path: Path) -> tuple[list[Rule], list[Rule]]:
    if not path.exists():
        raise FileNotFoundError(f"enforced rules TSV not found: {path}")
    rows: list[dict[str, str]] = []
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        for row in reader:
            rows.append(row)
    if len(rows) != 16:
        raise ValueError(f"expected 16 enforced-rule rows, got {len(rows)}")

    rules: list[Rule] = []
    for row in rows:
        tier = row["candidate_tier"].strip()
        if tier not in ALLOWED_TIERS:
            raise ValueError(f"{row['rule_id']}: invalid tier {tier!r}")
        applies_as = row["applies_as"].strip()
        priority_text = row["priority"].strip()
        priority = int(priority_text) if priority_text else None
        condition = row["condition_canonical"].strip()
        rules.append(
            Rule(
                rule_id=row["rule_id"].strip(),
                candidate_tier=tier,
                applies_to_branch=row["applies_to_branch"].strip(),
                lat_filter=parse_exact_membership_filter(row["applies_to_lat_band_filter"], LAT_BAND_VALUES),
                depth_filter=parse_exact_membership_filter(row["applies_to_depth_bin_filter"], DEPTH_BIN_LEFT_EDGES, upper_inclusive=False),
                recommended_weight=float(row["recommended_weight"]),
                exclude_from_primary=parse_bool(row["exclude_from_primary"]),
                notes=row["notes"],
                priority=priority,
                applies_as=applies_as,
                condition_canonical=condition,
                slice_lookup_table=row["slice_lookup_table"].strip(),
                ast=parse_condition(condition),
            )
        )

    first_match = [r for r in rules if r.applies_as == "first_match"]
    invariants = [r for r in rules if r.applies_as == "invariant"]
    if len(first_match) != 15 or len(invariants) != 1:
        raise ValueError(f"expected 15 first_match + 1 invariant, got {len(first_match)} + {len(invariants)}")
    priorities = [r.priority for r in first_match]
    if sorted(priorities) != list(range(1, 16)):
        raise ValueError(f"first_match priorities must be exactly 1..15, got {priorities}")
    if any(r.priority is not None for r in invariants):
        raise ValueError("invariant rules must not have priorities")
    return sorted(first_match, key=lambda r: int(r.priority or 99)), invariants
