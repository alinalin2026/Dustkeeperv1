.PHONY: demo test

demo:
	python -m dustkeeper demo

test:
	python -m unittest discover -s tests -p 'test_*.py'
