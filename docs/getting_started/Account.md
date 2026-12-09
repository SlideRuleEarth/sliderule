# Logging In

Use of SlideRule services requires an account with one of the following services to identify you as a user:

* [GitHub](https://github.com) - create a free account at [https://github.com/signup](https://github.com/signup)
* [NASA Earthdata Login](https://urs.earthdata.nasa.gov) - create a free account at [https://urs.earthdata.nasa.gov/users/new](https://urs.earthdata.nasa.gov/users/new)

SlideRule uses your account only to verify who you are; it does not need access to your repositories or data.  When you log in, the SlideRule login service (`login.slideruleearth.io`) verifies your identity with GitHub or Earthdata Login and issues you a SlideRule access token that is included in your requests to SlideRule services.

## Logging in from the web client

In the [SlideRule Web Client](https://client.slideruleearth.io), click the **Login** button in the top toolbar, choose **GitHub** or **NASA Earthdata Login**, and follow the prompts to sign in.  The web client remembers your choice until you log out.

## Logging in from the Python client

### Interactive login with GitHub

Interactive login from the Python client is only supported for GitHub accounts.  If you do not provide an access token, the first time you initialize the Python client it will automatically start the GitHub login process:

```python
from sliderule import sliderule
sliderule.init()
```

You will be prompted with something like the following, and a browser window will be opened for you (if one is available):

```
============================================================
GitHub Authentication Required
============================================================

Please visit: https://github.com/login/device

And enter this code: ABCD-1234

============================================================
Waiting for authorization...  /
```

Go to the link shown, enter the code, and authorize the SlideRule application.  The client finishes logging in once you have done so.  You have about one minute to complete this step before the client gives up; if it times out, run `sliderule.init()` again.

Your access token is cached in `~/.cache/sliderule/` so that you do not need to log in every time you run a script.  When the token expires, the client will prompt you to log in again.

Interactive login is only available for GitHub.  To log in with Earthdata Login from the Python client, use an Earthdata Login token as described below.

### Logging in with an access token

Instead of logging in interactively, you can give the Python client an access token issued by GitHub or Earthdata Login.  This is the only way to log in with Earthdata Login from the Python client, and it is also how scripts that run unattended (e.g. CI/CD pipelines, batch jobs, or remote servers without a browser) log in.

#### Earthdata Login token

Log in to [Earthdata Login](https://urs.earthdata.nasa.gov), open your profile, and select **Generate Token**.  Earthdata Login tokens expire; when yours does, generate a new one.  Provide the token in one of the following ways:

* Pass the token when initializing the client: `sliderule.init(edl_token="<token>")`
* Pass the token when creating a session: `sliderule.create_session(cluster="<cluster>", personal_access_token="<token>", auth_provider="edl")`
* Set the `SLIDERULE_EDL_TOKEN` environment variable to the token, and create a session with `sliderule.create_session(cluster="<cluster>", auth_provider="edl")`

#### GitHub personal access token

Generate a GitHub [personal access token (classic)](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens); see the [Private Clusters](../user_guide/articles/260120_private_clusters.md) article for the token permissions required.  Provide the token in one of the following ways:

* Set the `SLIDERULE_GITHUB_TOKEN` environment variable to the token
* Pass the token when initializing the client: `sliderule.init(github_token="<token>")`
* Pass the token when creating a session: `sliderule.create_session(cluster="<cluster>", personal_access_token="<token>")`

Treat your token like a password; do not commit it to source control or share it.

### Switching accounts

The client uses a cached SlideRule access token, if one is present and has not expired, before it looks at any token you provide.  To log in with a different account, delete `~/.cache/sliderule/sliderule_token.json` and initialize the client again.

## What your account gives you access to

Anyone with a GitHub or Earthdata Login account can log in and use the public SlideRule cluster.  Access to additional services, such as deploying private clusters, requires membership in the SlideRuleEarth organization.  Your GitHub account and your Earthdata Login account are separate SlideRule users, so membership is granted to the account you log in with.  See the [Security Model](../user_guide/articles/260312_security_model.md) and [Private Clusters](../user_guide/articles/260120_private_clusters.md) articles for details.
