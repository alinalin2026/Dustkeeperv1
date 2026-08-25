.PHONY: demo test table

demo:
	python -m dustkeeper demo

test:
	python -m unittest discover -s tests -p 'test_*.py'

table:
	python -m dustkeeper table
