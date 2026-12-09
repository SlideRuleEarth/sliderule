from runner import submit_handler, ValidationError
import pytest
import base64

lua_script = base64.b64encode("""
print("Hello World")
return "Nice to meet you", true
""".encode()).decode()

# a complete, valid request: each test changes one field, so it fails for that field alone
VALID = {"name": "hello_world", "script": lua_script, "args": ["--verbose"], "image": "sliderule-latest"}

def test_missing_name():
    with pytest.raises(KeyError, match="name"):
        submit_handler({k: v for k, v in VALID.items() if k != "name"}, "user")

def test_invalid_name():
    with pytest.raises(ValidationError, match="Invalid name supplied"):
        submit_handler(VALID | {"name": 1}, "user")

def test_empty_script():
    with pytest.raises(ValidationError, match="Empty script provided"):
        submit_handler(VALID | {"script": ""}, "user")

def test_invalid_args_type():
    with pytest.raises(ValidationError, match="Invalid arguments type"):
        submit_handler(VALID | {"args": 1}, "user") # a list or a string is accepted

def test_invalid_vcpus():
    with pytest.raises(ValidationError, match="Invalid vCPUs provided"):
        submit_handler(VALID | {"vcpus": 50}, "user")

def test_invalid_memory():
    with pytest.raises(ValidationError, match="Invalid memory provided"):
        submit_handler(VALID | {"memory": "lots"}, "user")
