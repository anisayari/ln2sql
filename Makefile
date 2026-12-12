clean:
	rm -f *.pyc
test:
	python -m pytest
lint:
	pep8 .
