import pytest
import arm_risk_validator as validator
from arm_risk_trial import signed


def test_single_use_revision_and_window(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    validator.init()
    doc = dict(
        issued=10,
        deadline=20,
        version=validator.VERSION,
        model=validator.MODEL,
        validator=validator.read("identity.json"),
        runner=validator.digest(validator.Path(validator.__file__).read_text()),
    )
    job = dict(
        kind="q06_issue",
        parent="root",
        record=doc,
        digest=validator.digest(["arm-risk/v1", "q06_issue", "root", doc]),
    )

    def answer(*args):
        return dict.fromkeys(
            validator.FIELDS, "This trial has limited observations."
        ) | dict(verdict="research_only")

    with pytest.raises(ValueError):
        validator.review(job, lambda: 20, answer)
    with pytest.raises(ValueError):
        validator.review(
            job | dict(record=doc | dict(grade="changed")), lambda: 11, answer
        )
    validator.review(job, lambda: 11, answer)
    response = validator.read(job["digest"] + ".review")
    assert signed(response["payload"]) == response
    with pytest.raises(FileExistsError):
        validator.review(job, lambda: 12, answer)
