# Contributing

Run the project's tests with Python 3.12 before opening a pull request.

~~~sh
python -m pip install -r requirements.txt pytest httpx
python -m pytest -q
docker compose config --quiet
~~~

Keep changes focused. Add a regression test when you fix order validation, duplicate delivery, persistence or exchange routing. Use synthetic payloads and mocked exchange responses in automated tests. Include the exchange, market type, action and observed status when reporting a routing problem. Remove credentials and identifying details from logs and screenshots.

See [Deployment](deployment.md) for local setup and alert payloads. Report sensitive issues using the [security policy](SECURITY.md).
