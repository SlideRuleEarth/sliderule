from runner import report_queue_handler, ValidationError
import pytest

def test_missing_job_id():
    with pytest.raises(ValidationError, match="Must supply job id"): # job_state has a default, job_id does not
        rsps = report_queue_handler({}, "na", ["developer"])

def test_job_state_wrong_type():
    with pytest.raises(RuntimeError):
        rsps = report_queue_handler({"job_state": 1}, "na", ["developer"])

def test_job_state_invalid():
    with pytest.raises(RuntimeError):
        rsps = report_queue_handler({"job_state": ["RUNNING", "WRONG"]}, "na", ["developer"])
