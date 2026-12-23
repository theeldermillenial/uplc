"""Record ``tests/golden/ledger_api_1.71.0.0.golden.json`` from the vibe-node ledger oracle.

NOT RECORDED YET: the three operations below are to be added to vibe-node's
``infra/ledger-oracle`` (cardano-node 11.2.4's library set, so
plutus-ledger-api 1.71.0.0 exactly as the node links it). Until the golden
exists, ``tests/test_ledger_api_golden.py`` skips.

Protocol: JSON lines on the oracle's stdin/stdout, one answer per request,
each echoing ``id``.

``{"id", "op": "plutus.deserialise_script", "ll": "PlutusV3", "pv": 10, "hex": "..."}``
    ``deserialiseScript ll (MajorProtocolVersion pv) bytes``. Answer
    ``{"id", "ok": true, "plc_version": [1, 1, 0]}`` or ``{"id", "ok": false,
    "show": show err, "pretty": show (pretty err)}``.

``{"id", "op": "plutus.mk_evaluation_context", "ll": "PlutusV3", "params": [int64...]}``
    ``runExcept (runWriterT (V<n>.mkEvaluationContext params))``. Answer
    ``{"id", "ok": true, "warnings": [show (pretty w)...]}`` or ``{"id", "ok":
    false, "show": show e, "pretty": show (pretty e)}``.

``{"id", "op": "plutus.evaluate_script", "ll", "pv", "hex", "args": [cbor hex...],
"budget": [cpu, mem] | null, "verbose": bool, "params": [int64...]}``
    ``mkEvaluationContext params``, ``deserialiseScript``, then
    ``evaluateScriptRestricting ll pv mode ctx (ExBudget cpu mem) script args``
    (``evaluateScriptCounting`` when ``budget`` is null), ``mode`` =
    ``Verbose`` or ``Quiet``; ``args`` decode with ``Data``'s ``Serialise``.
    Answer ``{"id", "decoded": bool, "decode_show": show err | null, "logs":
    [text], "ok": bool, "budget": [cpu, mem] | null, "show": show
    evaluationError | null}``.

The corpus group (every ``.flat`` under tests/, see
``ledger_api_cases.corpus_cases``) reuses ``plutus.deserialise_script``; its
golden requests name the file and its hash, and only ``show`` is kept.

Usage::

    python tests/oracle/record_ledger_api.py write <dir>      # <dir>/requests.jsonl
    docker run --rm -i <ledger-oracle image> serve < <dir>/requests.jsonl > <dir>/answers.jsonl
    python tests/oracle/record_ledger_api.py record <dir>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from ledger_api_cases import (  # noqa: E402
    CONTEXTS,
    CORPUS,
    DESERIALISE,
    EVALUATE,
    corpus_script,
)

GOLDEN = Path(__file__).parent.parent / "golden" / "ledger_api_1.71.0.0.golden.json"

_OPS = (
    ("plutus.deserialise_script", "deserialise", DESERIALISE),
    ("plutus.mk_evaluation_context", "contexts", CONTEXTS),
    ("plutus.evaluate_script", "evaluate", EVALUATE),
    ("plutus.deserialise_script", "corpus", CORPUS),
)


def write(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    with open(root / "requests.jsonl", "w") as f:
        for op, group, cases in _OPS:
            for name, case in cases.items():
                if group == "corpus":
                    # The file's bytes, not its name and hash.
                    req = {
                        "ll": case["ll"],
                        "pv": case["pv"],
                        "hex": corpus_script(case).hex(),
                    }
                else:
                    req = case
                f.write(json.dumps({"id": f"{group}/{name}", "op": op, **req}) + "\n")


def record(root: Path) -> None:
    answers = {}
    for line in (root / "answers.jsonl").read_text().splitlines():
        a = json.loads(line)
        # The ledger oracle's own failure answer carries a non-null
        # ``error_text`` (normal answers may carry ``error_text: null``).
        if a.get("error_text") is not None:
            raise SystemExit(
                f"the oracle could not answer {a['id']}: {a['error_text']}"
            )
        answers[a.pop("id")] = a
    golden: dict = {"oracle": "vibe-node ledger-oracle (cardano-node 11.2.4 libraries)"}
    for _op, group, cases in _OPS:
        golden[group] = {}
        for name, case in cases.items():
            answer = answers[f"{group}/{name}"]
            if group == "corpus":
                answer.pop("pretty", None)  # show is enough; keeps the file small
            golden[group][name] = {"request": case, "answer": answer}
    GOLDEN.write_text(json.dumps(golden, indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    cmd, d = sys.argv[1], Path(sys.argv[2])
    {"write": write, "record": record}[cmd](d)
