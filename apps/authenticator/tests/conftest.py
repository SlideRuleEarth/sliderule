import pytest

def pytest_addoption(parser):
    parser.addoption("--username", action="store", default=None)

@pytest.fixture(scope='session')
def username(request):
    value = request.config.option.username
    if value is None:
        pytest.skip()
    return value

@pytest.fixture
def fake_github(monkeypatch):
    """
    Answers the authenticator's calls to GitHub in place of a stub server
    """
    import github_oauth # imported here, not at the top: authenticator reads its environment when imported
    from oauth_helpers import FakeGitHub
    github = FakeGitHub(github_oauth)
    monkeypatch.setattr(github_oauth.requests, "post", github.post)
    monkeypatch.setattr(github_oauth.requests, "get", github.get)
    return github
