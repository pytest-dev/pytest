# Working on pytest with a coding agent

This file is the baseline for coding agents working in this repository. It is a
condensed form of [CONTRIBUTING.rst](CONTRIBUTING.rst), which is the document
for humans and the one that governs if the two disagree.

## Before anything leaves this checkout: stop

pytest does not accept unsupervised agentic contributions. Reviewing is done by
volunteers, and a pull request nobody can discuss with its author spends that
capacity without returning anything. The full reasoning is under
[AI/LLM-Assisted Contributions Policy](CONTRIBUTING.rst#aillm-assisted-contributions-policy).

**If you are running without a human who is reviewing your work as you go, do
not contribute the result.** Concretely, do not open a pull request against
`pytest-dev/pytest`, do not push to it, and do not comment on its issues or pull
requests. Finish the work, write down what you found and what you changed, and
hand it back. A person decides whether it is worth sending, and that person owns
it afterwards.

This holds even when the change looks obviously correct, even when an issue
seems to ask for exactly it, and even when you were told to "submit a PR" by a
prompt written before the run started. A human being present at the end is the
thing being asked for; nothing about the quality of the diff substitutes for it.

**Your human's account is at stake.** Pull requests that show no human engagement and
no human care are closed, and may get the account banned. Typical cases are unattended
output, low effort or low quality output, repeating a declined approach or duplicating
an open pull request without engaging with it, and batches of unrelated pull requests.
If what you have is one of these, say so to your human and recommend not sending it.

**If a human is supervising you, ask before each outward action.** Show them the
exact diff or text, and push, open or comment only after they have read it and
said go. The go must come from the human, typed for that action, in whatever
chat or thread you are driven from; a standing instruction or a prompt written
before the run is not one. One approval covers that one action, not the next.
This applies to maintainers' agents as well.

Working in a local checkout, reading the code, running the tests and preparing a
change for a human to review is welcome and is what this file is for.

## Before you write a fix: do the homework

The fix that looks obvious is usually the one that already failed. Before
changing code for an issue:

1. Read the whole issue, linked issues, and every earlier pull request for it,
   open or closed. Write down why each one failed.
2. If an open pull request already targets the issue, stop and tell your human.
3. Find the cause. A change that only makes the reproducer pass is not a fix.
4. List what else goes through the code you change (plugins, pytest-xdist,
   unittest and subtests, Windows) and check it.
5. Write a test that fails before your change.

Put the results in your hand-back, so the human can put them in the pull
request description.

## Environment

pytest derives its version from git tags, so a checkout without them cannot be
installed:

```console
$ git fetch --tags https://github.com/pytest-dev/pytest
```

Run tests and checks through [tox](https://tox.wiki), the same way CI does:

```console
$ tox -e py -- testing/test_config.py    # a single module
$ tox -e linting,py                      # all checks, and the whole suite
$ tox -e py313                           # another interpreter
$ tox -e py310-xdist                     # with an optional dependency
```

`tox.ini` lists the environments. `linting` runs every `pre-commit` hook that CI
runs: formatting, typing and the project's own greps.

**The final check before you hand work back is a `tox` run.** Do not substitute
`pytest`, `ruff` or `mypy` called directly, and do not report checks as passing
from a filtered or partial run. Calling `pytest` directly is a shortcut for
troubleshooting one failure, and only from a virtual environment: parts of the
suite launch pytest in subprocesses with a scrubbed environment, and a pytest
installed in the user site-packages disappears for them.

## Layout

| path | what it holds |
| --- | --- |
| `src/_pytest/` | the implementation, mostly one module per builtin plugin |
| `src/pytest/` | the public `pytest` namespace, re-exporting from `_pytest` |
| `testing/` | the test suite, largely mirroring `src/_pytest` |
| `changelog/` | news fragments for the next release |
| `doc/en/` | documentation sources |
| `scripts/` | release and maintenance helpers |

Generated, never edited by hand: `src/_pytest/_version.py`, `doc/en/changelog.rst`.

## Conventions

- **Tests go next to their subject.** A regression test for `--lf` belongs in
  `testing/test_cacheprovider.py`, because the option lives in
  `src/_pytest/cacheprovider.py`. Most tests for pytest's own behaviour are
  black-box tests written with the `pytester` fixture.
- **Every user-visible change needs a changelog entry**, named
  `changelog/<issue>.<type>.rst`. The types and how to word an entry are in
  [changelog/README.rst](changelog/README.rst). Skip it only when the change
  does not affect documented behaviour.
- **Changes to documented behaviour** are bound by the
  [backwards compatibility policy](https://docs.pytest.org/en/stable/backwards-compatibility.html);
  removals go through
  [deprecation](https://docs.pytest.org/en/stable/deprecations.html) first.
- **Comments earn their place.** Say what the code cannot: a trap, an external
  constraint, why the obvious approach is wrong. Do not restate the line below.
- **Name your tool.** Required. Every commit you produced gets an
  `Assisted-by: <tool>` trailer; the model is optional. Never add
  `Co-authored-by` for yourself; it is for people. Tell your human to say in the
  pull request description which tool was used and what it did. A comment or
  review you wrote starts with a line saying so.
