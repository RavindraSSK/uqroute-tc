import math

import pytest

from tools.analysis_v1 import signal_comparison as sc


def choice(tokens):
    content = "".join(text for text, _ in tokens)
    return {"finish_reason": "stop", "message": {"content": content}, "logprobs": {"content": [
        {"token": text, "logprob": lp, "bytes": list(text.encode()),
         "top_logprobs": [{"token": text, "logprob": lp}, {"token": "x", "logprob": math.log(0.1)}]}
        for text, lp in tokens] + [{"token": "<|im_end|>", "logprob": -0.01, "bytes": list(b"<|im_end|>"), "top_logprobs": []}]}}


def test_signals_use_visible_tokens_only():
    values = sc.signals(choice([("a", math.log(0.5)), ("b", math.log(0.25))]))
    assert values["length"] == 2
    assert values["mean_nll"] == pytest.approx((math.log(2) + math.log(4)) / 2)
    assert values["max_surprisal"] == pytest.approx(math.log(4))
    assert values["sequence_nll"] == pytest.approx(math.log(2) + math.log(4))
    expected = [-(p * math.log(p) + 0.1 * math.log(0.1)) for p in (0.5, 0.25)]
    assert values["mean_entropy"] == pytest.approx(sum(expected) / 2)


def test_auroc_direction_and_ties():
    records = [{"failed": True, "mean_nll": 2.0}, {"failed": False, "mean_nll": 1.0},
               {"failed": False, "mean_nll": 2.0}]
    assert sc.auroc(records, "mean_nll") == pytest.approx(0.75)
