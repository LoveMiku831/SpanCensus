import io
import json
import random
import unittest
from dataclasses import replace
from pathlib import Path

from spancensus import audit, load_spans
from spancensus.ingest import parse_span

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def span(
    i, parent=0, pair=(80, 20), op="chat", *, response=None, provider="test", trace=1, attrs=None
):
    fields = {"gen_ai.operation.name": op}
    for key, value in zip(("input", "output"), pair, strict=True):
        if value is not None:
            fields[f"gen_ai.usage.{key}_tokens"] = value
    if response:
        fields.update({"gen_ai.response.id": response, "gen_ai.provider.name": provider})
    fields.update(attrs or {})
    return parse_span(
        {
            "traceId": f"{trace:032x}",
            "spanId": f"{i:016x}",
            "parentSpanId": f"{parent:016x}",
            "attributes": fields,
        }
    )


def rows(*spans):
    return audit(spans)["traces"][0]["spans"]


class AccountingTests(unittest.TestCase):
    def test_example_is_reproducible(self):
        with (
            (EXAMPLES / "agent.jsonl").open() as current,
            (EXAMPLES / "baseline.json").open() as before,
        ):
            report = audit(load_spans(current, names=True), baseline=load_spans(before, names=True))
        expected = dict(
            raw=21300,
            counted=6600,
            input=5500,
            output=1100,
            overlap=14700,
            review=0,
            pending=0,
            calls=3,
            rollup=9600,
            response=3000,
            delivery=2100,
            cache_read=2944,
            reasoning=290,
        )
        self.assertEqual(expected, {k: report["summary"][k] for k in expected})
        self.assertEqual(report["delta"]["counted"], 600)
        self.assertEqual(report["delta"]["raw"], 15300)
        self.assertEqual(len(report["changes"]), 1)
        change = report["changes"][0]
        self.assertEqual(change["name"], "gateway.chat")
        self.assertEqual(change["delta"], dict(calls=0, input=600, output=0, counted=600))

    def test_response_and_delivery_each_removed_once(self):
        sdk, gateway = span(1, response="x"), span(2, 1, response="x")
        a, b = rows(gateway, sdk, sdk, gateway)
        self.assertEqual(a["target"], b["id"])
        self.assertEqual((a["overlap"], b["overlap"], b["counted"]), (200, 100, 100))

    def test_equal_siblings_and_retries_are_all_real_calls(self):
        for args in [
            ({}, {}),
            ({"response": "1"}, {"response": "2"}),
            ({"response": "1"}, {"response": "1", "provider": "other"}),
            ({"response": "1", "provider": None}, {"response": "1", "provider": None}),
        ]:
            with self.subTest(args=args):
                s = audit([span(1, **args[0]), span(2, **args[1])])["summary"]
                self.assertEqual((s["calls"], s["counted"], s["review"]), (2, 200, 0))

    def test_identity_is_trace_local(self):
        r = audit([span(1, response="x"), span(1, trace=2, response="x")])
        self.assertEqual(len(r["traces"]), 2)
        self.assertEqual(r["summary"]["counted"], 200)

    def test_nested_calls_without_identity_kept_and_flagged(self):
        self.assertEqual(rows(span(1), span(2, 1))[0]["issues"], ["nested"])
        a, b = rows(span(1, response="x"), span(2, 1, response="y"))
        self.assertEqual((a["tree_calls"], a["issues"], b["issues"]), (2, [], []))

    def test_same_total_different_pair_cannot_prove_rollup(self):
        parent, child = rows(span(1, op="invoke_agent"), span(2, 1, (60, 40)))
        self.assertEqual(parent["issues"], ["parent_gap"])
        self.assertEqual((parent["pending"], child["counted"]), (100, 100))

    def test_wrapper_without_usage_and_aggregate_dialect(self):
        parent = span(
            1,
            pair=(None, None),
            op="invoke_agent",
            attrs={
                "gen_ai.aggregated_usage.input_tokens": 80,
                "gen_ai.aggregated_usage.output_tokens": 20,
            },
        )
        a, b, c = rows(parent, span(2, 1, (None, None), "execute_tool"), span(3, 2))
        self.assertEqual([s["decision"] for s in (a, b, c)], ["rollup", "context", "counted"])
        self.assertEqual(rows(parent)[0]["issues"], ["no_child"])

    def test_conflicting_response_ids_quarantined(self):
        result = audit([span(1, response="x"), span(2, pair=(110, 20), response="x")])["summary"]
        self.assertEqual((result["counted"], result["pending"], result["review"]), (0, 230, 2))

    def test_fetch_requires_original_inference(self):
        poll = span(1, op="fetch_response", response="x")
        self.assertEqual(rows(poll)[0]["issues"], ["unmatched_fetch"])
        self.assertEqual(rows(poll, span(2, response="x"))[0]["decision"], "response")

    def test_partial_records_and_true_zero(self):
        self.assertEqual(rows(span(1, pair=(80, None)))[0]["pending"], 80)
        self.assertEqual(rows(span(1, pair=(0, 0)))[0]["decision"], "counted")
        self.assertEqual(rows(span(1, pair=(80, None), op="embeddings"))[0]["counted"], 80)
        self.assertEqual(rows(span(1, op="unknown"))[0]["pending"], 100)
        self.assertEqual(rows(span(1, op="step", pair=(None, None)))[0]["issues"], ["no_usage"])

    def test_total_only_and_dialect_conflicts(self):
        total = {"llm.token_count.total": 200}
        self.assertEqual(rows(span(1, pair=(None, None), attrs=total))[0]["pending"], 200)
        for attrs in (total, {"llm.token_count.prompt": 81}):
            self.assertEqual(rows(span(1, attrs=attrs))[0]["issues"], ["alias_conflict"])

    def test_cache_and_reasoning_are_subsets(self):
        data = {
            "gen_ai.usage.reasoning.output_tokens": 10,
            "gen_ai.usage.cache_creation.input_tokens": 10,
            "gen_ai.usage.cache_read.input_tokens": 70,
            "llm.token_count.prompt": 80,
            "llm.token_count.total": 100,
        }
        r = rows(span(1, attrs=data))[0]
        self.assertEqual((r["counted"], r["issues"]), (100, []))
        data["gen_ai.usage.cache_read.input_tokens"] = 71
        self.assertEqual(rows(span(1, attrs=data))[0]["issues"], ["detail_conflict"])

    def test_openinference_and_mixed_batches(self):
        raw = {
            "spanId": "B" * 16,
            "traceId": "A" * 32,
            "attributes": {
                "openinference.span.kind": "LLM",
                "llm.token_count.prompt": 10,
                "llm.token_count.completion": 2,
                "llm.token_count.prompt_details.cache_read": 5,
            },
        }
        payload = json.dumps({"resourceSpans": [{"scopeSpans": [{"spans": [raw]}]}]})
        result = audit(load_spans(io.StringIO(payload + "\n" + json.dumps([raw]))))
        self.assertEqual(result["traces"][0]["id"], "a" * 32)
        self.assertEqual(result["summary"]["delivery"], 12)
        self.assertEqual(result["summary"]["cache_read"], 5)

    def test_bad_usage_and_invalid_ids_rejected(self):
        for n in (True, -1, 0.5, "-1", " 1", 2**65):
            with self.assertRaises(ValueError):
                span(1, pair=(n, 0))
        for invalid in ("", "null", "[]", '{"resourceSpans":{}}', '{"traceId":"xyz"}', "[{}]"):
            with self.assertRaises(ValueError):
                load_spans(io.StringIO(invalid))
        with self.assertRaises(ValueError):
            span(0)

    def test_malformed_tree_and_conflicting_export_rejected(self):
        for records in [[span(1, 2), span(2, 1)], [span(1, 1)], [span(1), span(1, pair=(70, 30))]]:
            with self.assertRaises(ValueError):
                audit(records)
        self.assertEqual(rows(span(1, 99))[0]["issues"], ["orphan"])

    def test_deep_tree_is_iterative(self):
        nodes = [span(i, i - 1, (None, None), "chain") for i in range(1, 2100)]
        result = rows(*nodes, span(2100, 2099))
        self.assertEqual(result[0]["tree_input"], 80)
        self.assertEqual(result[-1]["depth"], 2099)

    def test_change_groups_can_cancel_out(self):
        a, b = span(1), replace(span(2), name="other")
        report = audit([replace(a, input=130), replace(b, input=30)], baseline=[a, b])
        self.assertEqual(report["delta"]["counted"], 0)
        self.assertEqual([x["delta"]["counted"] for x in report["changes"]], [50, -50])

    def test_permutation_invariance_and_ledger_conservation(self):
        rand = random.Random(4271)
        for _ in range(30):
            records = [span(1, op="invoke_agent", pair=(160, 40))]
            for i in range(2, 14):
                record = span(
                    i, 1, response=str(rand.randrange(4)), pair=(80, rand.choice((10, 20)))
                )
                records.extend([record] * rand.randint(1, 3))
            expected = audit(records)
            rand.shuffle(records)
            self.assertEqual(audit(records), expected)
            for row in [expected["summary"], *expected["traces"][0]["spans"]]:
                self.assertEqual(row["raw"], row["counted"] + row["pending"] + row["overlap"])
