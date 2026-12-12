.PHONY: install run test cov lint format check up up-monitoring down logs demo load

install:  ## Installe l'environnement local
	./setup.sh

run:  ## Lance le serveur de développement
	python manage.py runserver

test:  ## Lance les tests
	pytest

cov:  ## Tests + couverture (seuil 70 %)
	pytest --cov --cov-report=term-missing --cov-report=html

lint:  ## Vérifie PEP8, imports, docstrings Google
	ruff check . && ruff format --check .

format:  ## Formate le code
	ruff check --fix . && ruff format .

check:  ## Vérifications Django (migrations, sécurité)
	python manage.py makemigrations --check --dry-run
	DJANGO_ENV=production DJANGO_SECRET_KEY=$$(python -c "import secrets;print(secrets.token_urlsafe(50))") python manage.py check --deploy --fail-level ERROR

up:  ## Lance toute l'architecture (web, worker, PostgreSQL, Redis, stockage S3)
	docker compose up --build -d
	@echo "→ http://localhost:8000"

up-monitoring:  ## Idem + Prometheus (9090) et Grafana (3000)
	docker compose --profile monitoring up --build -d
	@echo "→ app http://localhost:8000 | Grafana http://localhost:3000 | Prometheus http://localhost:9090"

down:  ## Arrête tous les services
	docker compose --profile monitoring down

logs:  ## Suit les logs du web et du worker
	docker compose logs -f web worker

demo:  ## Crée un admin et le compte de démonstration dans les conteneurs
	docker compose exec web python manage.py createsuperuser
	docker compose exec web python manage.py seed_demo

load:  ## Test de charge (pip install -r loadtest/requirements.txt ; serveur en AI_MODE=fake)
	locust -f loadtest/locustfile.py --host http://localhost:8000
