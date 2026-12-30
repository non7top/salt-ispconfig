VERSION ?= 0.0.0
export DOCKER_UID := $(shell id -u)
export DOCKER_GID := $(shell id -g)
RUN = docker compose run --rm dev

.PHONY: test deb

test:
	$(RUN) python -m unittest discover -s tests -v; rc=$$?; docker compose down; exit $$rc

deb:
	$(RUN) sh packaging/build-deb.sh $(VERSION) dist; rc=$$?; docker compose down; exit $$rc
