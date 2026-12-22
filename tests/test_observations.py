from simulator.observations import align_commands, parse_observations


def test_only_timed_redacted_records_make_it_to_coaching():
    start = 1_800_000_000
    end = start + 10
    data = "\n".join(
        [
            "1799999999.500\t50\t0\tkubectl/get",
            "1800000002.250\t150\t1\tkubectl/get",
            "1800000003.000\t75\t0\tssh/connect",
            "1800000004.000\t25\t0\tkubectl/private-value",
            "1800000006.000\t25\t0\tprivate-input",
            "1800000007.000\t50\t300\tkubectl/logs",
            "1800000008.000\t11000\t0\tkubectl/describe",
        ]
    )
    rows = parse_observations(data, "W01", start, end)
    assert len(rows) == 2
    events = [[start, "X01", True], [start + 3, "X01", False]]
    evidence = align_commands(rows, events, start)
    assert evidence[0] == {
        "seconds": 2.25,
        "duration_ms": 150,
        "exit": 1,
        "machine": "W01",
        "category": "kubectl/get",
        "open_item": "X01",
    }
    assert evidence[1]["open_item"] is None
    assert parse_observations(data, "literal-hostname", start, end) == []


def test_command_detail_is_kept_off_candidate_api(tmp_path):
    import json

    from test_engine import pack, results

    from simulator.engine import Exam

    start = 1_800_000_000
    exam = Exam(tmp_path, pack(), 120, True)
    exam.action("start", {}, start)
    exam.action("submit", {}, start + 8)
    rows = parse_observations("1800000002.5\t42\t0\tkubectl/get", "W01", start, start + 8)
    exam.record_commands({"rows": rows, "sources_read": 1, "sources_expected": 2})
    exam.graded(results(), start + 9)
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["commands"]["rows"][0]["open_item"] == exam.ids[0]
    assert summary["command_observations"] == 1
    assert "commands" not in exam.public(start + 10)
    assert "kubectl/get" not in json.dumps(exam.public(start + 10))


def test_guest_reader_filters_before_transferring():
    from lab.read_command_observer import PRESENT, sanitized
    from simulator.observations import CATEGORY, ROW

    safe = b"1800000002.5\t42\t0\tkubectl/get\n"
    injected = b"1800000002.5\t42\t0\tkubectl/get fictional-value\n"
    assert sanitized(safe + injected, ROW, CATEGORY) == PRESENT + safe
