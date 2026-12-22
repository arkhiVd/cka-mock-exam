PY=.venv/bin/python
.PHONY: check test web desktop infra-check
check:
	git diff --check
	.venv/bin/ruff check simulator tests lab
	.venv/bin/ruff format --check simulator tests lab
	$(MAKE) test
test:
	$(PY) -m pytest -q tests
web:
	$(PY) web/build.py
	$(PY) -m pytest -q web/test_ui.py
desktop:
	bash lab/images.sh
infra-check:
	bash infra/check.sh
