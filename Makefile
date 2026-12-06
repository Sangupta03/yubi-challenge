PY ?= python3
export PYTHONPATH := src

.PHONY: run view demo test bench clean

run: test demo        ## one command: verify invariants, then price the sample market

view: test            ## tests, price, then open the report in a browser
	$(PY) -m fairband demo --out out --serve 8000

demo:
	$(PY) -m fairband demo --out out

test:
	$(PY) -m unittest discover -s tests -t .

bench:                ## full 10-seed benchmark, roughly 10 minutes on 2 CPUs
	$(PY) -m fairband bench --seeds 10 --out out

clean:
	rm -rf out
