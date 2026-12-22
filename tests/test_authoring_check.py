from lab.authoring_check import inspect


def pack():
    return {
        "name": "synthetic",
        "items": [
            {"id": "S01", "target": "host1", "title": "one", "body": "body"},
            {"id": "S02", "target": "host2", "title": "two", "body": "body"},
        ],
    }


def plan():
    return {
        "schema": 1,
        "desktop": "desk",
        "machines": {
            "room1": {"ip": "10.42.0.11", "user": "labworker", "key": "access", "port": 22},
            "room2": {"ip": "10.42.0.12", "user": "labworker", "key": "access", "port": 22},
        },
        "routes": {"host1": "room1", "host2": "room2"},
        "items": {
            "S01": {
                "setup": [{"machine": "room1", "script": "printf 'x\\n' > /tmp/x"}],
                "checks": [
                    {
                        "machine": "room1",
                        "label": "Value present",
                        "script": "test -f /tmp/x && grep -qx x /tmp/x",
                        "note_fail": "missing",
                        "note_unknown": "unavailable",
                    }
                ],
            },
            "S02": {
                "setup": [],
                "checks": [
                    {
                        "machine": "room2",
                        "label": "File untouched",
                        "script": "rm -f /tmp/y; exit 0",
                        "note_fail": "changed",
                        "note_unknown": "unavailable",
                    }
                ],
            },
        },
    }


def test_inspect_reports_only_counts_and_opaque_ids():
    report = inspect(pack(), plan())
    assert report["items"] == 2
    assert report["checks"] == 2
    assert report["routes"] == 2
    assert report["early_exit_items"] == ["S02"]
    assert report["mutating_check_items"] == ["S02"]
    assert "rm -f" not in str(report)
    assert "test -f" not in str(report)


def test_inspect_finds_shell_syntax_failure():
    broken = plan()
    broken["items"]["S01"]["checks"][0]["script"] = "if true; then echo no"
    report = inspect(pack(), broken)
    assert report["bash_failures"] == ["check:S01:0"]
