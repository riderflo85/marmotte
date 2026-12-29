---
paths:
  - "backend/marmotte/**/tests/**"
  - "backend/pyproject.toml"
---

# Tests du back

- pytest, pytest-django, pytest-env. Les tests ne lisent jamais le `.env` du développeur : pytest-env (`[tool.pytest.ini_options]` de `backend/pyproject.toml`) vide `MARMOTTE_ENV_FILE` et fixe `DJANGO_SETTINGS_MODULE`, `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`. Une variable lue par les réglages pendant les tests s'ajoute à cette liste `env`, jamais dans un `conftest.py` (trop tard : pytest-django charge les réglages avant).
- Emplacement : dans le module testé, `backend/marmotte/<module>/tests/` : `tests_models/`, `tests_schemas/`, `tests_views/`, ou `test_<sujet>.py` à la racine de `tests/`. Chaque dossier a son `__init__.py`. Un fichier porte le nom de l'objet testé (`test_health.py`).
- Format : une classe par objet testé (`TestHealthView`, `TestGetConfigValue`) ; chaque test a une docstring d'une ligne (en anglais), puis les commentaires `# GIVEN`, `# WHEN`, `# THEN` (`# WHEN / THEN` autour d'un `pytest.raises`). Modèle : `backend/marmotte/base/tests/test_settings.py`.
- Vues : la fixture `client` de pytest-django (`client.get("/api/…")`), en vérifiant le code HTTP et le JSON. Base de données (à partir du lot 3) : `@pytest.mark.django_db` sur la classe.
- La base de test est un fichier SQLite en WAL (`DATA_DIR / "test-marmotte.sqlite3"`, `DATABASES["default"]["TEST"]`), pas une base en mémoire : les tests à fils voient les verrous de la production.
- Un test qui lance des fils, ou qui ouvre plusieurs connexions, prend `@pytest.mark.django_db(transaction=True)` : le `django_db` par défaut enveloppe le test dans une transaction, qui en mode `IMMEDIATE` garde le verrou d'écriture dans le fil du test, et les autres fils attendent ou échouent. Il en va de même d'un test qui doit continuer à écrire après qu'une écriture a échoué (dans la transaction du test, l'échec la marque à annuler). Chaque fil ferme sa connexion à la fin (`connections.close_all()`).
- Environnement : `monkeypatch` (`setenv`, `delenv`, `setattr`). Une variable posée par le code testé (pas par `monkeypatch`) se nettoie en la posant puis la retirant avec `monkeypatch` avant l'appel. Pas de `unittest.mock` sans raison.
- Points d'entrée (`manage.py`, `asgi.py`, services) : un sous-processus `subprocess.run([sys.executable, …])` avec un environnement explicite et `MARMOTTE_ENV_FILE=""`.
- Marqueurs : `hardware` (vrai matériel, sur le Pi seulement), `model` (fichier YAMNet requis), `bench` (banc d'essai complet). La CI lance `-m "not hardware and not model and not bench"`. Jamais de réseau ni de matériel réel hors de ces marqueurs : le matériel passe par sa version simulée (P63).
- Lancer : `cd backend && uv run pytest <chemin>::<Classe>::<test>`, la suite de la CI, en parallèle, avec `uv run pytest -n 5 --maxschedchunk 1 -m "not hardware and not model and not bench"`, tout le dépôt avec `just test`. Sans filtre de marqueurs, `uv run pytest` lance aussi les tests du vrai matériel, du modèle et du banc.
