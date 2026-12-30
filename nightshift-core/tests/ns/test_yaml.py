"""The YAML-subset parser and writer (records.py) against pyyaml and the repo's own files."""

import glob
from pathlib import Path

import pytest
import yaml

from nslib import UsageError
from nslib.records import dump_yaml, join_front_matter, parse_yaml, split_front_matter

CORE = Path(__file__).resolve().parents[2]
FILES = sorted(glob.glob(str(CORE / "tests/config/fixtures/**/*.yaml"), recursive=True)
               + glob.glob(str(CORE / "registry/effects/*.yaml")))


@pytest.mark.parametrize("path", FILES, ids=lambda p: Path(p).name)
def test_reads_repo_yaml_like_pyyaml(path):
    text = Path(path).read_text()
    assert parse_yaml(text) == yaml.safe_load(text)


SAMPLES = {
    "scalars": "a: 1\nb: 2.5\nc: true\nd: null\ne: hello world\nf: \"07:00\"\ng: 'it''s'\n",
    "flow": "l: [a, b, \"c, d\"]\nm: {k: v, n: [1, 2]}\nempty: []\nem: {}\n",
    "block": "list:\n  - one\n  - two\nmaps:\n  - name: x\n    at: 3\n  - name: y\nnested:\n  deep:\n    deeper: 1\n",
    "same-indent list": "key:\n- a\n- b\nother: 1\n",
    "comments": "# top\na: 1 # trailing\nb: \"x # not a comment\"\nc: a#b\n",
    "list in list": "x:\n  -\n    - 1\n    - 2\n",
}


def test_times_stay_strings():
    # pyyaml would make a datetime; records keep the text, so JSON output is exact
    assert parse_yaml("t: 2026-12-30T10:00:00Z\nd: 2026-12-30\n") == {"t": "2026-12-30T10:00:00Z", "d": "2026-12-30"}


@pytest.mark.parametrize("name", SAMPLES)
def test_samples_match_pyyaml(name):
    text = SAMPLES[name]
    assert parse_yaml(text) == yaml.safe_load(text)


ROUND = [
    {"a": "plain", "b": "needs: quote", "c": "07:00", "d": "true", "e": "123", "f": "", "g": None,
     "h": [1, "two", None], "i": {"j": {"k": [{"x": 1, "y": "z"}, {"x": 2}]}}, "l": [],
     "m": {}, "n": "- dash", "o": "[bracket", "p": "a, b", "q": "line\nbreak", "r": "#hash",
     "s": 'say "hi"', "t": "it's", "u": 1.5, "v": False, "w": [[1, 2], [3]], "x": "no",
     "y": {"kind": "pr", "pr": 12, "commit": "abc1234"}, "z": [{"a": [1, {"b": 2}]}]},
]


@pytest.mark.parametrize("obj", ROUND)
def test_dump_round_trips_and_pyyaml_agrees(obj):
    text = dump_yaml(obj)
    assert parse_yaml(text) == obj
    assert yaml.safe_load(text) == obj


@pytest.mark.parametrize("bad", [
    "a: &anchor 1\n", "a: !tag x\n", "a: |\n  multi\n", "a: 1\na: 2\n",
    "a: 1\n   b: 2\n", "a: [1, 2\n", "a: \"open\n", "just words\nmore: 1\n",
])
def test_outside_the_subset_is_a_usage_error(bad):
    with pytest.raises(UsageError):
        parse_yaml(bad)


def test_front_matter_round_trip():
    fields = {"id": "x", "list": ["a", "b"]}
    text = join_front_matter(fields, "Body text.\n\n---\nnot front matter\n")
    got, body = split_front_matter(text)
    assert got == fields
    assert body == "Body text.\n\n---\nnot front matter\n"
    assert split_front_matter("no front matter") == ({}, "no front matter")
